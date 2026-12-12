import io
from datetime import date, datetime, timedelta
from email.utils import parseaddr
import re
from unittest.mock import patch
from PIL import Image
from django.core import mail
from .models import CoverThumbnail, EmailChallenge, Recovery
from .views import new_recovery
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.models import User
from django.test import Client, TestCase

from .models import Game


class ShelfTests(TestCase):
    def setUp(self):
        self.owner=User.objects.create_user("player",password="ten-characters")
        self.other=User.objects.create_user("visitor",password="another-password")
        self.client.force_login(self.owner)

    def post(self,path,data,client=None):
        return (client or self.client).post("/api/"+path+"/",data,content_type="application/json")

    def test_calendar_and_access(self):
        card={"title":"Test game","platform":"PC","progress":2,"note":"private memo","deadline":"2027-01-11",
              "periods":[["2026-12-29","2027-01-03"],["2027-01-07","2027-01-07"]]}
        game=self.post("games",card).json()["game"]
        gid=game["id"]
        self.assertEqual(game["periods"],card["periods"])
        other=Client()
        other.force_login(self.other)
        self.assertEqual(self.post(f"games/{gid}",{"progress":3},other).status_code,404)
        self.assertEqual(self.post(f"games/{gid}/delete",{},other).status_code,404)
        self.assertEqual(self.post("sharing",{"scope":"card","enabled":True,"game_id":gid},other).status_code,404)
        extra_day = {"day":"2027-01-08"}
        self.assertEqual(self.post(f"games/{gid}/schedule", extra_day, other).status_code, 404)
        for _ in range(2):
            self.assertEqual(self.post(f"games/{gid}/schedule", extra_day).status_code, 200)
        self.assertEqual(Game.objects.get(pk=gid).periods.count(), 3)
        paths={}
        for scope in ("card","library","calendar"):
            args={"scope":scope,"game_id":gid,"enabled":True}
            token=self.post("sharing",args).json()["token"]
            paths[scope]=f"/api/shared/{token}/"
            shared=Client().get(paths[scope]).json()["games"][0]
            self.assertNotIn("note",shared)
            self.assertEqual("periods" in shared,scope=="calendar")
            self.assertEqual(shared["deadline"],card["deadline"])
            self.assertEqual(Client().post(paths[scope]).status_code,405)
        self.post("sharing",{"scope":"card","game_id":gid,"enabled":False})
        self.assertEqual(Client().get(paths["card"]).status_code,404)
        self.assertEqual(Client().get(paths["calendar"]).status_code,200)
        self.assertEqual(self.post(f"games/{gid}",{"title":"Changed","periods":[["2026-12-10","2026-12-01"]]}).status_code,400)
        self.assertEqual(Game.objects.get(pk=gid).title,"Test game")

    def test_recovery_and_csrf(self):
        other=Client()
        data={"email":"fresh@example.org"}
        self.assertEqual(self.post("account/register",data,other).status_code,200)
        self.assertFalse(User.objects.filter(username="fresh").exists())
        message=mail.outbox[-1]
        self.assertEqual(len(message.to),1)
        self.assertEqual(message.alternatives[0].mimetype,"text/html")
        self.assertTrue(message.extra_headers["Message-ID"].endswith("@"+parseaddr(message.from_email)[1].split("@")[1]+">"))
        code=re.search(r"\b\d{6}\b",mail.outbox[-1].body)[0]
        self.assertEqual(self.post("account/verify",{"code":code,"password":"enough-characters"},Client()).status_code,400)
        self.assertEqual(self.post("account/verify",{"code":code,"password":"enough-characters"},other).status_code,200)
        self.assertEqual(other.get("/api/state/").json()["email"],"fresh@example.org")
        self.post("account/logout",{},other)
        for name in ("fresh","FRESH@EXAMPLE.ORG"):
            self.assertEqual(self.post("account/login",{"username":name,"password":"enough-characters"},other).status_code,200)
            self.post("account/logout",{},other)
        issued = datetime(2026, 12, 1, 8, 57)
        with patch.object(default_token_generator, "_now", return_value=issued):
            self.assertEqual(self.post("account/forgot",data,other).json()["lifetime"],"2 ч")
        self.assertIn("2 ч", mail.outbox[-1].body)
        self.assertIn("2 ч", mail.outbox[-1].alternatives[0].content)
        uid,token=re.search(r"#reset/([^/]+)/([^\s]+)",mail.outbox[-1].body).groups()
        reset={"uid":uid,"token":token,"password":"new-password-123"}
        # An expired attempt must leave the token unused for the boundary checks.
        with patch.object(default_token_generator, "_now", return_value=issued+timedelta(hours=2,seconds=1)):
            self.assertEqual(self.post("account/reset",reset,other).status_code,400)
        with patch.object(default_token_generator, "_now", return_value=issued+timedelta(hours=2)):
            self.assertEqual(self.post("account/reset",reset,other).status_code,200)
            self.assertEqual(self.post("account/reset",reset,other).status_code,400)
        self.assertEqual(self.post("account/login",{"username":"fresh","password":"enough-characters"},other).status_code,400)
        secured=Client(enforce_csrf_checks=True)
        self.assertEqual(self.post("account/login",data,secured).status_code,403)
        self.assertTrue(User.objects.get(username="fresh").password.startswith("argon2$"))

    def test_legacy_binding_and_code_limits(self):
        new_recovery(self.owner)
        fields={"email":"sample@example.org","password":"ten-characters"}
        self.assertEqual(self.post("account/bind",fields).status_code,200)
        code=re.search(r"\b\d{6}\b",mail.outbox[-1].body)[0]
        wrong="000000" if code!="000000" else "111111"
        self.assertEqual(self.post("account/bind-verify",{"code":wrong}).status_code,400)
        self.assertEqual(EmailChallenge.objects.get().remaining,4)
        self.assertEqual(self.post("account/verify",{"code":code,"password":"new-password-123"}).status_code,400)
        self.assertEqual(self.post("account/bind-verify",{"code":code}).status_code,200)
        self.assertFalse(Recovery.objects.filter(owner=self.owner).exists())
        self.assertEqual(self.owner.verifiedaddress.address,"sample@example.org")
        self.assertEqual(self.post("account/forgot",{"email":"nobody@example.org"}).status_code,200)
        self.assertEqual(len(mail.outbox),1)

    @patch("hub.previews.timezone.localdate", return_value=date(2027,1,6))
    def test_social_preview_and_revocation(self, localdate):
        card={"title":"Visible game","platform":"PC","start_override":"2027-01-01","deadline":"2027-01-11","note":"Hidden private note"}
        saved=self.post("games",card).json()["game"]
        source="https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"
        Game.objects.filter(pk=saved["id"]).update(cover=source)
        buffer=io.BytesIO()
        Image.new("RGB",(200,100),(240,17,110)).save(buffer,"PNG")
        CoverThumbnail.objects.create(game_id=saved["id"],source=source,image=buffer.getvalue())
        self.post("games",{"title":"Another month","platform":"PS5","deadline":"2027-02-11","start_override":"2027-02-01"})
        t=self.post("sharing",{"scope":"calendar","enabled":True}).json()["token"]
        path=f"/s/{t}/"
        guest=Client()
        page=guest.get(path+"?month=2027-01")
        self.assertContains(page,'property="og:image"')
        self.assertContains(page,'Visible game')
        self.assertNotContains(page,'Another month')
        self.assertNotContains(page,'Hidden private note')
        pic=guest.get(path+"preview.png?month=2027-01")
        with Image.open(io.BytesIO(pic.content)) as rendered:
            self.assertEqual(rendered.size,(1600,840))
            self.assertGreater(sum(n for n, rgb in rendered.getcolors(100000) if rgb==(240,17,110)),1000)
        # Jan 5, 6 and 7 are adjacent cells in row two. Sample the same cover.
        y = 174 + 644//5
        with Image.open(io.BytesIO(pic.content)) as rendered:
            yesterday = 38 + 219
            today = yesterday + 219
            tomorrow = today + 219
            self.assertEqual(rendered.getpixel((today+90,y+2)), (213,248,108))
            self.assertEqual(rendered.getpixel((tomorrow+90,y+2)), (240,17,110))
            past_strip = rendered.crop((yesterday+60,y+49,yesterday+110,y+50))
            self.assertEqual(len(past_strip.getcolors()), 2)
            self.assertLess(max(rgb[0] for _,rgb in past_strip.getcolors()), 180)
        localdate.return_value=date(2027,1,7)
        self.assertNotEqual(page["X-Calendar-Version"],guest.head(path+"?month=2027-01")["X-Calendar-Version"])
        self.assertEqual(guest.head(path).status_code,200)
        self.post("sharing",{"scope":"calendar","enabled":False})
        self.assertEqual(guest.get(path+"preview.png?month=2027-01").status_code,404)

    def test_named_calendar_filters_and_access(self):
        for label, name in [("ПК", "Computer"), ("PS5 Pro", "Console"), ("Xbox", "Third")]:
            self.post("games", {"title":name,"platform":label,"deadline":"2027-01-11","note":"Secret memo"})
        config = {"scope":"calendar","enabled":True}
        token = self.post("sharing", config).json()["token"]
        paths = ["/player/calendar", "/player/calendar/preview.png", "/api/calendar/player/"]
        guest = Client()
        for path in paths:
            self.assertEqual(guest.get(path).status_code,404)
        self.post("sharing", {**config,"named":True})
        query = "?month=2027-01&p=pc&p=ps5-pro"
        page = guest.get(paths[0]+query)
        for name in ["Computer", "Console", "player/calendar/preview.png"]:
            self.assertContains(page,name)
        for name in ["Third", "Secret memo", token]:
            self.assertNotContains(page,name)
        self.assertNotEqual(page["X-Calendar-Version"],guest.head(paths[0]+"?month=2027-01")["X-Calendar-Version"])
        self.assertEqual(guest.get(paths[1]+query).status_code,200)
        self.assertEqual(self.client.get(paths[2]).json()["mode"],"calendar")
        self.assertNotContains(guest.get(paths[2]),"Secret memo")
        self.assertEqual(guest.get("/visitor/calendar").status_code,404)
        self.post("sharing", {**config,"named":False})
        for path in paths:
            self.assertEqual(guest.get(path).status_code,404)
        self.assertEqual(guest.head(f"/s/{token}/").status_code,200)
        self.post("sharing", {**config,"named":True})
        self.post("sharing", {**config,"enabled":False})
        self.assertEqual(guest.get(paths[0]).status_code,404)
        self.assertEqual(guest.head(f"/s/{token}/").status_code,404)

    def test_password_change_keeps_this_session_and_expires_other_sessions(self):
        second=Client()
        second.force_login(self.owner)
        fields={"current":"ten-characters","password":"new-passphrase","repeat":"new-passphrase"}
        self.assertEqual(self.post("account/password",fields,Client()).status_code,404)
        for invalid in [{"current":"wrong"},{"repeat":"wrong"},{"password":"short","repeat":"short"}]:
            self.assertEqual(self.post("account/password",{**fields,**invalid}).status_code,400)
        self.owner.refresh_from_db()
        reset=default_token_generator.make_token(self.owner)
        self.assertEqual(self.post("account/password",fields).status_code,200)
        self.owner.refresh_from_db()
        self.assertFalse(default_token_generator.check_token(self.owner,reset))
        self.assertTrue(self.owner.check_password(fields["password"]))
        self.assertFalse(self.owner.check_password(fields["current"]))
        self.assertEqual(self.client.get("/api/state/").json()["mode"],"owner")
        self.assertEqual(second.get("/api/state/").json()["mode"],"guest")

    def test_rename_and_old_address_reservation(self):
        from .accounts import nickname
        from django.core.exceptions import ValidationError
        guest=Client()
        token=self.post("sharing",{"scope":"library","enabled":True,"named":True}).json()["token"]
        args={"nickname":"Next.Player","current":"ten-characters"}
        for invalid in [{"nickname":"visitor"},{"nickname":"x/y"},{"nickname":""},{"current":"wrong"}]:
            self.assertEqual(self.post("account/nickname",{**args,**invalid}).status_code,400)
        self.assertEqual(self.post("account/nickname",args).status_code,200)
        self.assertEqual(guest.get("/player/library").status_code,404)
        self.assertEqual(guest.get("/next.player/library").status_code,200)
        self.assertEqual(guest.get("/next.player/calendar").status_code,404)
        self.assertEqual(guest.get(f"/api/shared/{token}/").json()["username"],"next.player")
        self.assertEqual(self.client.get("/api/state/").json()["username"],"next.player")
        with self.assertRaises(ValidationError):
            nickname({"nickname":"PLAYER"},"")
        self.assertNotEqual(nickname({},"player@example.com"),"player")
        self.assertEqual(self.post("account/nickname",{**args,"nickname":"player"}).status_code,200)
        self.assertEqual(guest.get("/player/library").status_code,200)

    def test_library_name_is_separate(self):
        self.post("sharing",{"scope":"calendar","enabled":True,"named":True})
        config={"scope":"library","enabled":True}
        token=self.post("sharing",config).json()["token"]
        guest=Client()
        self.assertEqual(guest.get("/player/library").status_code,404)
        self.post("sharing",{**config,"named":True})
        self.assertNotContains(guest.get("/player/library"),token)
        self.assertCountEqual(guest.get("/api/library/player/").json()["pages"],["library","calendar"])
        self.assertEqual(guest.get(f"/api/shared/{token}/").json()["pages"],[])
        self.assertEqual(guest.get("/api/library/player/").json()["mode"],"library")
        self.post("sharing",{**config,"named":False})
        self.assertEqual(guest.get("/api/library/player/").status_code,404)
        self.assertEqual(guest.get("/api/calendar/player/").json()["pages"],["calendar"])
        self.assertEqual(guest.head(f"/s/{token}/").status_code,200)
        self.assertEqual(guest.get("/player/calendar").status_code,200)

    def test_catalog_and_private_collection(self):
        with patch("hub.editions.catalog_cards",return_value=[]), patch("hub.catalog.lookup",return_value=[{"title":"Example","platform":"PS5","release":"2027"}]):
            self.assertEqual(self.client.get("/api/catalog/?q=test").json()["results"][0]["release"],"2027")
        self.assertEqual(Client().get("/api/catalog/").status_code,401)
        self.assertEqual(self.post("games",{"title":"Example","platform":"ПК","cover":"https://unknown.example/x"}).status_code,400)
    def test_calendar_transitions_and_shared_days(self):
        from datetime import date
        from .previews import snapshot
        from .models import Share
        with patch("hub.planner.timezone.localdate",return_value=date(2026,12,1)):
            game=self.post("games",{"title":"Rising","platform":"ПК","deadline":"2026-12-06","progress":1}).json()["game"]
        gid=game["id"]
        self.assertEqual(game["automatic"],["2026-12-01","2026-12-06"])
        self.post("sharing",{"scope":"calendar","enabled":True})
        share=Share.objects.get(owner=self.owner)
        self.assertEqual(set(snapshot(share,date(2026,12,1))["days"]),set(range(1,7)))
        self.post(f"games/{gid}",{"deadline":""})
        self.assertEqual(len(snapshot(share,date(2027,2,1))["days"]),28)
        with patch("hub.planner.timezone.localdate",return_value=date(2026,12,4)):
            paused=self.post(f"games/{gid}",{"queue":"Отложена"}).json()["game"]
        self.assertIsNone(paused["automatic"])
        self.assertIn(["2026-12-01","2026-12-04"],paused["periods"])
        with patch("hub.planner.timezone.localdate",return_value=date(2026,12,7)):
            self.post(f"games/{gid}/move",{"lane":"playing","anchor":None})
        with patch("hub.planner.timezone.localdate",return_value=date(2026,12,9)):
            self.post(f"games/{gid}",{"progress":3})
        self.assertEqual(set(snapshot(share,date(2026,12,1))["days"]),{1,2,3,4,7,8,9})

    def test_board_positions_and_preferences(self):
        games=[Game.objects.create(title=n,platform="PS5 Pro",owner=self.owner) for n in ["A","B","C"]]
        other_game=Game.objects.create(title="D",platform="PS5",owner=self.other)
        pk=games[2].pk
        self.assertEqual(self.post(f"games/{pk}/move",{"lane":"waiting","anchor":games[0].pk}).status_code,200)
        self.assertEqual(list(Game.objects.filter(owner=self.owner).values_list("title",flat=True)),["C","A","B"])
        self.assertEqual(self.post(f"games/{pk}/move",{"lane":"playing","anchor":other_game.pk}).status_code,400)
        self.assertEqual(self.post(f"games/{other_game.pk}/move",{"lane":"playing"}).status_code,404)
        self.post("platforms",{"platforms":["PS5 Pro","ПК"]})
        self.assertEqual(self.client.get("/api/state/").json()["platforms"],["PS5 Pro","ПК"])
        self.assertEqual(self.client.get("/api/metadata/?title=GTA+6").json()["info"]["releases"]["PS5"],"19.11.2026")
    def test_steam_identity_uses_numeric_app_id(self):
        from . import editions
        from django.core.cache import cache
        cache.delete("wiki-editions:v1:Q717600")
        claims = {"P31":[{"mainsnak":{"datavalue":{"value":{"id":"Q7889"}}}}]}
        with patch.object(editions,"steam_item",return_value="Q717600") as resolve, patch.object(
                editions,"wiki",return_value={"entities":{"Q717600":{"claims":claims}}}):
            info = editions.metadata("Metal Gear Solid V","steam:287700")
        resolve.assert_called_once_with("287700","Metal Gear Solid V")
        self.assertEqual(info["qid"],"Q717600")
        cache.delete("wiki-editions:v1:Q717600")
    def test_deadline_chain_and_manual_start(self):
        from datetime import date
        from .models import Share
        from .previews import snapshot
        def add(title, platform, deadline, **args):
            return self.post("games",dict(title=title,platform=platform,deadline=deadline,**args)).json()["game"]["id"]
        with patch("hub.planner.timezone.localdate",return_value=date(2026,12,1)):
            rising=add("Rising","ПК","2026-12-06",progress=1)
            titan=add("Titanfall","ПК","2026-12-13")
            halo=add("Halo","ПК","2026-12-27")
            re=add("RE2","ПК / VR","2027-01-05")
            gta=add("GTA","PS5 Pro","2027-01-31")
        self.post("sharing",{"scope":"calendar","enabled":True})
        share=Share.objects.get(owner=self.owner)
        def ranges():
            shared=self.client.get("/api/shared/"+share.token+"/").json()
            return {g["id"]:g["automatic"] for g in shared["games"]}
        self.assertEqual(ranges(),{rising:["2026-12-01","2026-12-06"],titan:["2026-12-07","2026-12-13"],
                                   halo:["2026-12-14","2026-12-27"],re:["2026-12-28","2027-01-05"],gta:["2026-12-01","2027-01-31"]})
        dec=snapshot(share,date(2026,12,1))
        self.assertEqual({dec["titles"][i] for i in dec["days"][13]},{"Titanfall","GTA"})
        url="/s/"+share.token+"/?month=2026-12"
        version=self.client.head(url)["X-Calendar-Version"]
        self.post(f"games/{titan}",{"start_override":"2026-12-04"})
        self.assertEqual(ranges()[titan][0],"2026-12-04")
        self.assertNotEqual(self.client.head(url)["X-Calendar-Version"],version)
        self.assertEqual(self.post(f"games/{titan}",{"start_override":"2026-12-14"}).status_code,400)
        self.post(f"games/{titan}",{"start_override":"","deadline":"2026-12-15"})
        self.assertEqual(ranges()[halo][0],"2026-12-16")
        self.assertEqual(self.post("plan-start",{"id":halo,"deadline":"2026-12-27","platform":"ПК","queue":"В очереди"}).json()["start"],"2026-12-16")
        self.post(f"games/{titan}",{"queue":"Отложена"})
        self.assertEqual(ranges()[halo][0],"2026-12-07")
        self.post(f"games/{halo}",{"deadline":""})
        self.assertIsNone(ranges().get(halo))
        with patch("hub.planner.timezone.localdate",return_value=date(2026,12,4)):
            self.post(f"games/{rising}",{"progress":3})
        self.assertEqual(ranges()[re][0],"2026-12-05")
