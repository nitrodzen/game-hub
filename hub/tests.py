from unittest.mock import patch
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
        data={"username":"fresh","password":"easy-to-remember-123"}
        registered=self.post("account/register",data,other).json()
        self.assertTrue(registered["recovery"])
        self.assertEqual(other.get("/api/state/").json()["games"],[])
        self.post("account/logout",{},other)
        data.update(code=registered["recovery"],password="new-password-123")
        renewed=self.post("account/recover",data,other).json()
        self.assertNotEqual(renewed["recovery"],data["code"])
        self.assertEqual(self.post("account/recover",data,other).status_code,400)
        secured=Client(enforce_csrf_checks=True)
        self.assertEqual(self.post("account/login",data,secured).status_code,403)
        self.assertTrue(User.objects.get(username="fresh").password.startswith("argon2$"))

    def test_catalog_and_private_collection(self):
        with patch("hub.catalog.lookup",return_value=[{"title":"Example","platform":"PS5","release":"2027"}]):
            self.assertEqual(self.client.get("/api/catalog/?q=test").json()["results"][0]["release"],"2027")
        self.assertEqual(Client().get("/api/catalog/").status_code,401)
        self.assertEqual(self.post("games",{"title":"Example","platform":"ПК","cover":"https://unknown.example/x"}).status_code,400)
