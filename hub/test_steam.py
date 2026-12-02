from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone

from . import steam
from .models import Game, Share, SteamAccount, SteamStats


class SteamTests(TestCase):
    def setUp(self):
        self.owner=User.objects.create_user(username="shelf-user")
        self.client.force_login(self.owner)

    def post(self,path,**data):
        return self.client.post("/api/steam/"+path+"/",data,content_type="application/json")

    def test_confirm_link(self):
        link=self.post("start").json()["url"]
        auth=parse_qs(urlsplit(link).query)
        callback=auth["openid.return_to"][0]
        identity="https://steamcommunity.com/openid/id/76561198000000000"
        params={"openid.ns":steam.NAMESPACE,"openid.op_endpoint":steam.OPENID,"openid.mode":"id_res",
                "openid.claimed_id":identity,"openid.identity":identity,"openid.return_to":callback,
                "openid.response_nonce":timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ")+"fixture",
                "openid.signed":",".join(steam.REQUIRED_SIGNED),"openid.assoc_handle":"test","openid.sig":"test",
                "state":parse_qs(urlsplit(callback).query)["state"][0]}
        url="/steam/return/"
        self.assertEqual(Client().get(url,params).url,"/#steam-login")
        with patch.object(steam.catalog._http,"open",return_value=BytesIO(b"is_valid:false\n")):
            self.assertEqual(self.client.get(url,params).url,"/#steam-expired")
        with patch.object(steam.catalog._http,"open",return_value=BytesIO(b"ns:openid\nis_valid:true\n")):
            self.assertEqual(self.client.get(url,params).url,"/#steam-linked")
        self.assertEqual(SteamAccount.objects.get(owner=self.owner).steam_id,identity.rsplit("/",1)[1])
        self.assertEqual(self.client.get(url,params).url,"/#steam-expired")

    def test_wiki_card_without_cover_uses_steam_store_id(self):
        def claim(value):
            return {"mainsnak":{"datavalue":{"value":value}}}
        entity = {"claims":{"P31":[claim({"id":"Q7889"})], "P1733":[claim("1091500")]}}
        with patch("hub.editions.wiki",return_value={"entities":{"Q3182559":entity}}):
            response = self.client.post("/api/games/", {"title":"Cyberpunk 2077","platform":"ПК",
                "source_id":"wiki:Q3182559","cover":""}, content_type="application/json")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["game"]["cover"],
            "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/1091500/header.jpg")

    def test_select_sync_and_unlink(self):
        account=SteamAccount.objects.create(owner=self.owner,steam_id="76561198000000000")
        game=Game.objects.create(owner=self.owner,title="Custom name",platform="ПК / VR",progress=1,
            source_id="steam:90",note="keep",position=7)
        other=User.objects.create_user(username="second-user")
        Game.objects.create(owner=other,title="Other library",platform="ПК",source_id="steam:90")
        library={"response":{"game_count":2,"games":[{"appid":90,"name":"Steam name","playtime_forever":125},
                                                     {"appid":91,"name":"Another","playtime_forever":0}]}}
        stats={"playerstats":{"success":True,"achievements":[{"achieved":1},{"achieved":0}]}}
        with patch.object(steam,"web_api",return_value=library):
            self.assertEqual(self.post("sync").status_code,200)
            self.assertEqual(self.post("sync").status_code,400)
        rows=self.client.get("/api/steam/library/?matches=1").json()["games"]
        self.assertEqual([(r["id"],r["match"]) for r in rows],[(90,"Custom name")])
        self.assertEqual([(r["id"], r["linked"]) for r in rows], [(90, True)])
        self.assertEqual(list(SteamStats.objects.values_list("game_id","minutes")), [(game.pk,125)])
        self.assertEqual(self.post("select",app_id=999).status_code,404)
        with patch.object(steam,"web_api",return_value=stats), patch.object(steam.artwork,"prepare_thumbnail"):
            for _ in range(2):
                self.assertEqual(self.post("select",app_id=90).json()["game_id"],game.pk)
            new=self.post("select",app_id=91).json()["game_id"]
        self.assertEqual(Game.objects.filter(owner=self.owner).count(),2)
        self.assertEqual(Game.objects.get(pk=new).platform,"ПК")
        state=self.client.get("/api/state/").json()
        row=next(g for g in state["games"] if g["id"]==game.pk)
        self.assertEqual(row["steam"],{"minutes":125,"unlocked":1,"total":2})
        self.assertEqual((row["progress"],row["note"]),(1,"keep"))
        share=Share.objects.create(owner=self.owner,scope="library",token="steam-test")
        public=Client().get("/api/shared/"+share.token+"/").json()
        self.assertNotIn("steam",public["games"][0])
        card_share=Share.objects.create(owner=self.owner,scope="card",game=game,token="card-stats")
        cards=Client().get("/api/shared/"+card_share.token+"/").json()["games"]
        self.assertEqual([card["id"] for card in cards],[game.pk])
        self.assertEqual(cards[0]["steam"],row["steam"])
        self.assertNotIn("note",cards[0])
        SteamAccount.objects.filter(pk=account.pk).update(attempted=timezone.now()-timedelta(days=1))
        with patch.object(steam,"web_api",return_value={"response":{}}):
            self.assertEqual(self.post("sync").status_code,400)
        self.assertEqual(self.client.get("/api/steam/library/").json()["count"],2)
        self.post("unlink")
        self.assertFalse(SteamStats.objects.exists())
        self.assertEqual(Game.objects.filter(owner=self.owner).count(),2)
        self.assertFalse(self.client.get("/api/steam/library/").json()["connected"])

    def test_auto_sync_create_edit_and_background(self):
        account=SteamAccount.objects.create(owner=self.owner,steam_id="76561198000000000")
        games=[{"appid":100,"name":"First","playtime_forever":142},
               {"appid":200,"name":"Second","playtime_forever":0},
               {"appid":300,"name":"Second","playtime_forever":18}]
        library={"response":{"game_count":3,"games":games}}
        def save(pk=None, **data):
            url="/api/games/" + (f"{pk}/" if pk else "")
            result=self.client.post(url,data,content_type="application/json")
            self.assertEqual(result.status_code,200,result.content)
            return result.json()["game"]
        pc=save(title="First",platform="ПК")
        console=save(title="First",platform="PS5 Pro")
        with patch.object(steam,"web_api",return_value=library):
            self.post("sync")
        self.assertEqual(list(SteamStats.objects.values_list("game_id","minutes")),[(pc["id"],142)])
        achievements={"playerstats":{"success":True,"achievements":[{"achieved":1}]}}
        with patch.object(steam,"web_api",return_value=achievements) as first_fetch:
            copy=save(title="FIRST",platform="Steam Deck")
            self.assertEqual(copy["steam"],{"minutes":142,"total":1,"unlocked":1})
            self.assertEqual(copy["progress"],3)
            self.assertEqual(Game.objects.get(pk=pc["id"]).progress,3)
            self.assertEqual(Game.objects.get(pk=console["id"]).progress,0)
            first_fetch.assert_called_once_with("ISteamUserStats/GetPlayerAchievements",steamid=account.steam_id,appid=100)
            ambiguous=save(title="Second",platform="ПК")
            self.assertNotIn("steam",ambiguous)
            explicit=save(ambiguous["id"],source_id="steam:300")
            self.assertEqual(explicit["steam"]["minutes"],18)
            missing=save(title="First",platform="ПК",source_id="steam:999")
            self.assertNotIn("steam",missing)
            self.assertNotIn("steam",save(copy["id"],platform="Xbox One"))
            self.assertEqual(save(console["id"],platform="Linux")["steam"]["minutes"],142)
            self.assertNotIn("steam",save(console["id"],title="Other title"))
        account.refresh_from_db()
        self.assertTrue(account.refresh_requested)
        with patch.object(steam,"web_api",side_effect=ValidationError("Unavailable")):
            copies=save(title="First",platform="ПК / VR")
        self.assertEqual(copies["steam"]["minutes"],142)
        SteamStats.objects.update(checked=None)
        SteamAccount.objects.filter(pk=account.pk).update(attempted=timezone.now()-timedelta(minutes=3))
        games.append({"appid":999,"name":"First 2026","playtime_forever":0})
        called=[]
        def provider(method,**kwargs):
            if "GetOwnedGames" in method:
                return library
            called.append(kwargs["appid"])
            return {"playerstats":{"success":True,"achievements":[{"achieved":1}]}}
        with patch.object(steam,"configured",return_value=True), patch.object(steam,"web_api",side_effect=provider):
            call_command("sync_steam",verbosity=0)
        self.assertCountEqual(called,[100,300,999])
        self.assertEqual(SteamStats.objects.get(game_id=copies["id"]).unlocked,1)
        self.assertEqual(SteamStats.objects.get(game_id=missing["id"]).minutes,0)
        self.assertFalse(SteamStats.objects.filter(game_id=console["id"]).exists())

    def test_private_library_does_not_auto_attach_cached_game(self):
        account=SteamAccount.objects.create(owner=self.owner,steam_id="76561198000000000",
            library=[{"id":7,"name":"Private game","minutes":30}],sync_error="Private")
        result=self.client.post("/api/games/",{"title":"Private game","platform":"ПК"},content_type="application/json")
        self.assertEqual(result.status_code,200)
        self.assertNotIn("steam",result.json()["game"])
        self.assertFalse(SteamStats.objects.filter(account=account).exists())
