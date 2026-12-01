from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import User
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
        self.assertEqual(SteamStats.objects.count(),0)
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
        SteamAccount.objects.filter(pk=account.pk).update(attempted=timezone.now()-timedelta(days=1))
        with patch.object(steam,"web_api",return_value={"response":{}}):
            self.assertEqual(self.post("sync").status_code,400)
        self.assertEqual(self.client.get("/api/steam/library/").json()["count"],2)
        self.post("unlink")
        self.assertFalse(SteamStats.objects.exists())
        self.assertEqual(Game.objects.filter(owner=self.owner).count(),2)
        self.assertFalse(self.client.get("/api/steam/library/").json()["connected"])
