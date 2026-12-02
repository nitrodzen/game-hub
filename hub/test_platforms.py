from unittest.mock import patch
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta

from . import platform_sync as sync
from .models import Game, PlatformLibrary, Share


class ConsoleTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="one")
        self.client.force_login(self.owner)

    def post(self, path, **body):
        return self.client.post("/api/"+path+"/", body, content_type="application/json")

    @patch.dict("os.environ", {"GAMEHUB_XBL_PUBLIC":"public", "GAMEHUB_XBL_SECRET":"private"})
    def test_confirm_sync_unlink(self):
        played = Game.objects.create(owner=self.owner, title="Example", platform="Xbox Series X|S")
        pc = Game.objects.create(owner=self.owner, title="Example", platform="ПК")
        Game.objects.create(owner=self.owner, title="Example", platform="PS5 Pro")
        self.assertIn("api.xbl.io/app/auth/", self.post("xbox/start").json()["url"])
        with patch("hub.platform_views.xbox_api", return_value={"app_key":"private-user-token","gamertag":"Example","xuid":"12345"}):
            self.assertEqual(self.client.get("/xbox/return/?code=test").url, "/#xbox-confirm")
        self.assertFalse(PlatformLibrary.objects.exists())
        choice = self.client.get("/api/xbox/confirm/").json()
        self.assertEqual(self.post("xbox/confirm", confirmation="wrong").status_code,400)
        self.assertEqual(self.post("xbox/confirm", confirmation=choice["confirmation"]).status_code,200)
        self.assertEqual(self.post("xbox/confirm", confirmation=choice["confirmation"]).status_code,400)
        account = PlatformLibrary.objects.get()
        self.assertNotIn("private-user-token",account.credential)
        titles = {"titles":[{"titleId":"99","type":"Game","name":"Example","devices":["Scarlett","Win32"],
                            "achievement":{"currentAchievements":2,"totalAchievements":60}}]}
        stats = {"statlistscollection":[{"stats":[{"titleid":"99","name":"MinutesPlayed","value":"142","xuid":"12345"}]}]}
        with patch.object(sync,"xbox_api", side_effect=[titles, stats]):
            sync.refresh_due()
        state = self.client.get("/api/state/").json()
        matched = {g["id"] for g in state["games"] if "xbox" in g["services"]}
        self.assertEqual(matched,{pc.pk, played.pk})
        self.assertEqual(next(g for g in state["games"] if g["id"]==pc.pk)["services"]["xbox"]["minutes"],142)
        self.assertNotIn(account.credential, str(self.client.get("/api/connections/").json()))
        share=Share.objects.create(owner=self.owner,scope="library",token="public-console-test")
        self.assertNotIn("services",self.client.get("/api/shared/"+share.token+"/").json()["games"][0])
        share=Share.objects.create(owner=self.owner,scope="card",game=pc,token="single-console-card")
        public=self.client.get("/api/shared/"+share.token+"/").json()["games"][0]
        self.assertEqual(public["services"],{"xbox":{"minutes":142,"unlocked":2,"total":60}})
        PlatformLibrary.objects.update(attempted=timezone.now()-timedelta(days=2),updated=timezone.now()-timedelta(days=1))
        with patch.object(sync,"xbox_api", side_effect=sync.ValidationError("Unavailable")):
            sync.refresh_due()
        account.refresh_from_db()
        self.assertEqual(account.games[0]["minutes"],142)
        self.assertEqual(self.post("connections/xbox/unlink").status_code,200)
        self.assertFalse(PlatformLibrary.objects.exists())
        self.assertEqual(Game.objects.count(),3)

    def test_psray_proof_and_platform_match(self):
        from . import psray
        profile={"psnid":"Example","account_id":"12456","is_profile_public":True}
        with patch.object(psray,"profile",return_value=profile):
            marker=self.post("psn/start",handle="Example").json()["marker"]
            psray.profile.assert_not_called()
            self.assertEqual(self.post("psn/start",handle="example").json()["marker"], marker)
            self.assertEqual(self.client.get("/api/connections/").json()["psn_pending_handle"], "Example")
            self.assertEqual(self.post("psn/confirm").status_code,400)
            profile["text_left"]={"body":marker}
            self.assertEqual(self.post("psn/confirm").status_code,200)
        card=Game.objects.create(owner=self.owner,title="Fall Guys",platform="PS5 Pro")
        Game.objects.create(owner=self.owner,title="Fall Guys",platform="ПК")
        with patch.object(psray,"profile",return_value=profile), patch.object(psray,"lookup",return_value=80), patch.object(
                psray,"trophy_stats",return_value={"minutes":None,"total":35,"unlocked":15}):
            sync.refresh_due()
        games=self.client.get("/api/state/").json()["games"]
        self.assertEqual([g["id"] for g in games if g["services"]],[card.pk])
        self.assertEqual(games[0]["services"]["psn"]["unlocked"],15)
        self.assertIsNone(games[0]["services"]["psn"]["minutes"])
        card.refresh_from_db()
        self.assertEqual(card.progress,0)
        account=PlatformLibrary.objects.get()
        for unlocked,total,expected in [(0,0,0),(35,35,3)]:
            account.games[0].update(unlocked=unlocked,total=total)
            sync.finish_snapshot(account)
            card.refresh_from_db()
            self.assertEqual(card.progress,expected)
        self.assertEqual(Game.objects.get(platform="ПК").progress,0)
        account=PlatformLibrary.objects.get()
        account.games[0]["checked"]=0
        account.attempted=None
        account.save()
        with patch.object(psray,"profile",return_value={**profile,"is_profile_public":False}):
            sync.refresh_due()
        self.assertEqual(PlatformLibrary.objects.get().games,[])
        self.post("connections/psn/unlink")
        self.assertFalse(PlatformLibrary.objects.exists())
