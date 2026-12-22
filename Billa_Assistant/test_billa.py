"""Automated tests for Billa Smart Home Voice Assistant."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

import app as billa_app
from android_tv_client import AndroidTVError
from atomberg_client import AtombergError
from cert_utils import ensure_https_cert
from home_bridges import SmartHomeHub
from intent_parser import parse_intent


class TestBillaIntents(unittest.TestCase):
    def test_bhojpuri_roman_fan_on_and_speed(self):
        res = parse_intent("Billa pankha chalu kar da")
        self.assertTrue(res["wake_detected"])
        self.assertEqual(res["language"], "bhojpuri")
        self.assertEqual(res["device"], "fan")
        self.assertEqual(res["action"], "on")

        res2 = parse_intent("Billa pankha ke speed 4 kar da")
        self.assertEqual(res2["language"], "bhojpuri")
        self.assertEqual(res2["device"], "fan")
        self.assertEqual(res2["action"], "set_speed")
        self.assertEqual(res2["params"]["speed"], 4)

    def test_bhojpuri_devanagari(self):
        res = parse_intent("बिल्ला पंखा बंद कर द")
        self.assertTrue(res["wake_detected"])
        self.assertEqual(res["language"], "bhojpuri")
        self.assertEqual(res["device"], "fan")
        self.assertEqual(res["action"], "off")

        res2 = parse_intent("बिल्ला बत्ती बार द")
        self.assertEqual(res2["language"], "bhojpuri")
        self.assertEqual(res2["device"], "light")
        self.assertEqual(res2["action"], "on")

        res3 = parse_intent("बिल्ला पंखा की बत्ती बार द")
        self.assertEqual(res3["language"], "bhojpuri")
        self.assertEqual(res3["device"], "fan")
        self.assertEqual(res3["action"], "led_on")

    def test_hindi_commands(self):
        res = parse_intent("बिल्ला एसी 22 डिग्री कर दो")
        self.assertEqual(res["language"], "hindi")
        self.assertEqual(res["device"], "ac")
        self.assertEqual(res["action"], "set_temp")
        self.assertEqual(res["params"]["temperature"], 22)

        res2 = parse_intent("Billa TV par YouTube khol do")
        self.assertEqual(res2["language"], "hindi")
        self.assertEqual(res2["device"], "tv")
        self.assertEqual(res2["action"], "open_app")
        self.assertEqual(res2["params"]["app"], "YouTube")

    def test_english_commands(self):
        res = parse_intent("Hey Billa turn on the fan at speed 5")
        self.assertTrue(res["wake_detected"])
        self.assertEqual(res["language"], "english")
        self.assertEqual(res["device"], "fan")
        self.assertEqual(res["action"], "set_speed")
        self.assertEqual(res["params"]["speed"], 5)

        res2 = parse_intent("Billa turn off everything")
        self.assertEqual(res2["device"], "all")
        self.assertEqual(res2["action"], "off")

    def test_fan_timer_and_sleep(self):
        res = parse_intent("Billa fan me 6 ghanta ka timer laga do")
        self.assertEqual(res["device"], "fan")
        self.assertEqual(res["action"], "set_timer")
        self.assertEqual(res["params"]["timer"], 4)

        res2 = parse_intent("Billa pankha sleep mode on")
        self.assertEqual(res2["device"], "fan")
        self.assertEqual(res2["action"], "sleep_on")

    def test_tv_channel_and_volume(self):
        r1 = parse_intent("Billa TV channel change karo")
        self.assertEqual(r1["device"], "tv")
        self.assertEqual(r1["action"], "channel_up")

        r2 = parse_intent("बिल्ला चैनल 105 लगा द")
        self.assertEqual(r2["language"], "bhojpuri")
        self.assertEqual(r2["device"], "tv")
        self.assertEqual(r2["action"], "set_channel")
        self.assertEqual(r2["params"]["channel"], 105)

        r3 = parse_intent("Billa TV ki awaaz kam karo")
        self.assertEqual(r3["device"], "tv")
        self.assertEqual(r3["action"], "volume_down")

        r4 = parse_intent("Billa awaaz badha da")
        self.assertEqual(r4["language"], "bhojpuri")
        self.assertEqual(r4["device"], "tv")
        self.assertEqual(r4["action"], "volume_up")


class TestBillaServerAndAtomberg(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        cfg = os.path.join(self.tmpdir.name, "cfg.json")
        st = os.path.join(self.tmpdir.name, "st.json")
        self.orig_hub = billa_app.hub
        billa_app.hub = SmartHomeHub(config_path=cfg, state_path=st)
        billa_app.app.secret_key = billa_app.hub.get_session_secret()
        self.client = billa_app.app.test_client()
        # First-time setup: create account then login with mobile number
        reg_res = self.client.post("/api/auth/register", json={"name": "Tester", "mobile": "9876543210"})
        self.assertEqual(reg_res.status_code, 201)
        login_res = self.client.post("/api/auth/login", json={"mobile": "9876543210"})
        self.assertEqual(login_res.status_code, 200)

    def tearDown(self):
        billa_app.hub = self.orig_hub
        self.tmpdir.cleanup()

    def test_index_and_command_flow(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"BILLA", r.data)

        r2 = self.client.post("/api/command", json={"text": "Billa pankha chalu kar da"})
        self.assertEqual(r2.status_code, 200)
        payload = r2.get_json()
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["state"]["fan"]["power"])
        self.assertEqual(payload["intent"]["language"], "bhojpuri")
        self.assertIn("मालिक", payload["reply"])

        r3 = self.client.post("/api/command", json={"text": "Billa AC 23 pe kar da"})
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(r3.get_json()["state"]["ac"]["temperature"], 23)
        self.assertTrue(r3.get_json()["state"]["ac"]["power"])

        r4 = self.client.post("/api/command", json={"text": "Billa TV mute kar da"})
        self.assertEqual(r4.status_code, 200)
        self.assertTrue(r4.get_json()["state"]["tv"]["muted"])

    def test_atomberg_503_offline_handling(self):
        billa_app.hub.config["atomberg"].update({
            "enabled": True,
            "api_key": "dummy_key",
            "refresh_token": "dummy_tok",
            "device_id": "fan123",
        })
        billa_app.hub.atomberg.update_credentials("dummy_key", "dummy_tok")

        with patch.object(
            billa_app.hub.atomberg,
            "send_command",
            side_effect=AtombergError("Offline", status_code=503, offline=True),
        ):
            r = self.client.post("/api/command", json={"text": "Billa pankha chalu kar da"})
            self.assertEqual(r.status_code, 200)
            data = r.get_json()
            self.assertFalse(data["execution"]["ok"])
            self.assertTrue(data["execution"]["offline_error"])
            self.assertIn("503", data["reply"])
            # Atomic rollback: UI fan state stays OFF instead of lying!
            self.assertFalse(data["state"]["fan"]["power"])
            self.assertFalse(data["state"]["fan"]["online"])

    def test_android_tv_adb_dispatch(self):
        billa_app.hub.config["android_tv"].update({"enabled": True, "host": "192.168.1.55", "port": 5555})
        billa_app.hub.android_tv.configure("192.168.1.55", 5555)
        commands_sent = []

        def fake_shell(cmd):
            commands_sent.append(cmd)
            if "monkey" in cmd:
                return "Events injected: 1"
            return ""

        with patch.object(billa_app.hub.android_tv, "shell", side_effect=fake_shell):
            r1 = self.client.post("/api/command", json={"text": "Billa TV channel change karo"})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.get_json()["execution"]["tv"]["target"], "android_tv_adb")

            r2 = self.client.post("/api/command", json={"text": "बिल्ला चैनल 24 लगा द"})
            self.assertEqual(r2.status_code, 200)

            r3 = self.client.post("/api/command", json={"text": "Billa TV par JioCinema khol do"})
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(r3.get_json()["state"]["tv"]["app"], "JioCinema")

            r4 = self.client.post("/api/command", json={"text": "Billa TV pause karo"})
            self.assertEqual(r4.status_code, 200)

        self.assertIn("input keyevent 166", commands_sent)  # channel_up
        self.assertIn("input keyevent 9 && input keyevent 11 && input keyevent 66", commands_sent)  # channel 24 + enter
        self.assertTrue(any("com.jio.media.ondemand" in c for c in commands_sent))
        self.assertIn("input keyevent 85", commands_sent)  # play_pause

    def test_broadlink_ac_dispatch(self):
        billa_app.hub.config["broadlink"].update({"enabled": True, "host": "192.168.1.60"})
        billa_app.hub.ir_client.codes = {"ac_22": "AQID"}
        with patch.object(billa_app.hub.ir_client, "send_slot", return_value=True) as mock_send:
            r = self.client.post("/api/command", json={"text": "Billa AC 22 degree pe kar da"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["execution"]["ac"]["target"], "broadlink_ir")
            mock_send.assert_called_once_with("ac_22", host="192.168.1.60")

            # Nearest temperature fallback: 23°C maps to learned ac_22!
            r_near = self.client.post("/api/command", json={"text": "Billa AC 23 degree pe kar da"})
            self.assertEqual(r_near.status_code, 200)
            mock_send.assert_called_with("ac_22", host="192.168.1.60")

        # Unlearned IR code with Broadlink enabled must fail honestly & rollback AC state
        billa_app.hub.ir_client.codes = {}
        r_fail = self.client.post("/api/command", json={"text": "Billa AC off kar da"}).get_json()
        self.assertFalse(r_fail["execution"]["ok"])
        self.assertIn("ac_error", r_fail["execution"])
        self.assertFalse(r_fail["state"]["ac"]["online"])

    def test_android_tv_wol_and_health_check(self):
        billa_app.hub.config["android_tv"].update({
            "enabled": True,
            "host": "192.168.1.55",
            "port": 5555,
            "mac_address": "AA:BB:CC:DD:EE:FF",
        })
        billa_app.hub.android_tv.configure("192.168.1.55", 5555, mac_address="AA:BB:CC:DD:EE:FF")

        with patch.object(billa_app.hub.android_tv, "shell", side_effect=AndroidTVError("Asleep")), \
             patch.object(billa_app.hub.android_tv, "send_wol", return_value=True) as mock_wol, \
             patch("android_tv_client.time.sleep", return_value=None):
            r = self.client.post("/api/command", json={"text": "Billa TV on karo"}).get_json()
            self.assertTrue(r["execution"]["ok"])
            self.assertTrue(r["execution"]["tv"]["wol_sent"])
            mock_wol.assert_called_once_with("AA:BB:CC:DD:EE:FF", host_hint="192.168.1.55")

        # Pre-demo health check endpoint works for simulator & live devices
        for dev in ("fan", "tv", "ac"):
            if dev == "tv":
                with patch.object(billa_app.hub.android_tv, "test_connection", return_value={"model": "MiTV", "mac_address": "AA:BB:CC:DD:EE:FF"}):
                    res = self.client.post("/api/test/device", json={"device": dev})
                    self.assertEqual(res.status_code, 200)
            else:
                res = self.client.post("/api/test/device", json={"device": dev})
                self.assertEqual(res.status_code, 200)

    def test_universal_fan_drivers_and_all_activities(self):
        # 1. Broadlink IR Fan (Orient / Crompton / Havells / Pedestal etc.)
        self.client.post("/api/config/fan", json={"driver": "broadlink_ir", "name": "Crompton Ceiling Fan"})
        billa_app.hub.ir_client.codes = {"fan_on": "AA==", "fan_speed_4": "BB==", "fan_swing": "CC=="}
        with patch.object(billa_app.hub.ir_client, "send_slot", return_value=True) as mock_ir:
            r1 = self.client.post("/api/command", json={"text": "बिल्ला पंखा चालू करा"}).get_json()
            self.assertEqual(r1["execution"]["fan"]["slot"], "fan_on")
            r2 = self.client.post("/api/command", json={"text": "Billa orient fan speed 4 kar da"}).get_json()
            self.assertEqual(r2["execution"]["fan"]["slot"], "fan_speed_4")
            r3 = self.client.post("/api/command", json={"text": "Billa fan swing on karo"}).get_json()
            self.assertTrue(r3["state"]["fan"]["swing"])
            mock_ir.assert_called_with("fan_swing", host="")

        # 2. Tasmota / ESP Local Wi-Fi Fan
        self.client.post("/api/config/fan", json={"driver": "tasmota", "tasmota_url": "http://192.168.1.70"})
        with patch("home_bridges.requests.get") as mock_get:
            mock_get.return_value.raise_for_status = lambda: None
            r_tas = self.client.post("/api/command", json={"text": "Billa pankha reverse mode on karo"}).get_json()
            self.assertTrue(r_tas["state"]["fan"]["reverse"])
            r_spd = self.client.post("/api/command", json={"text": "Billa fan speed 50 percent kar do"}).get_json()
            self.assertEqual(r_spd["state"]["fan"]["speed"], 3)
            self.assertTrue(mock_get.called)

        # 3. Home Assistant Fan entity (Tuya / SmartLife / Wipro)
        self.client.post("/api/config/preferences", json={"bridges": {"ha_url": "http://ha.local:8123", "ha_token": "tok"}})
        self.client.post("/api/config/fan", json={"driver": "home_assistant", "ha_fan_entity": "fan.bedroom"})
        with patch("home_bridges.dispatch_home_assistant", return_value={"target": "home_assistant"}) as mock_ha:
            r_ha = self.client.post("/api/command", json={"text": "Billa fan speed medium karo"}).get_json()
            self.assertEqual(r_ha["state"]["fan"]["speed"], 3)
            mock_ha.assert_called_once()

        # 4. AC swing & timer must route to AC (not Fan!)
        r_ac_sw = self.client.post("/api/command", json={"text": "Billa AC swing on karo"}).get_json()
        self.assertEqual(r_ac_sw["intent"]["device"], "ac")
        self.assertEqual(r_ac_sw["intent"]["action"], "swing_on")
        self.assertTrue(r_ac_sw["state"]["ac"]["swing"])

        r_ac_tm = self.client.post("/api/command", json={"text": "Billa AC me 2 ghante ka timer laga do"}).get_json()
        self.assertEqual(r_ac_tm["intent"]["device"], "ac")
        self.assertEqual(r_ac_tm["intent"]["action"], "set_timer")
        self.assertEqual(r_ac_tm["state"]["ac"]["timer"], 2)

    def test_room_light_scenes_and_timers(self):
        # 1. Room Light voice & driver test (Bhojpuri / Hindi / English)
        r1 = self.client.post("/api/command", json={"text": "बिल्ला लाइट बार द"}).get_json()
        self.assertEqual(r1["intent"]["device"], "light")
        self.assertEqual(r1["intent"]["language"], "bhojpuri")
        self.assertTrue(r1["state"]["light"]["power"])

        r2 = self.client.post("/api/command", json={"text": "Billa light neela kar da"}).get_json()
        self.assertEqual(r2["intent"]["device"], "light")
        self.assertEqual(r2["state"]["light"]["color"], "blue")

        # Tasmota Smart Bulb driver
        self.client.post("/api/config/light", json={"driver": "tasmota", "tasmota_url": "http://192.168.1.75"})
        with patch("home_bridges.requests.get") as mock_get:
            mock_get.return_value.raise_for_status = lambda: None
            r_dim = self.client.post("/api/command", json={"text": "Billa light brightness 40 percent karo"}).get_json()
            self.assertEqual(r_dim["state"]["light"]["brightness"], 40)
            self.assertTrue(mock_get.called)

        # Reset light & fan to simulator for scene test
        self.client.post("/api/config/light", json={"driver": "simulator"})
        self.client.post("/api/config/fan", json={"driver": "simulator"})

        # 2. Smart Scenes (Movie Mode & Good Night)
        r_mov = self.client.post("/api/command", json={"text": "Billa movie mode"}).get_json()
        self.assertEqual(r_mov["intent"]["device"], "scene")
        self.assertEqual(r_mov["state"]["light"]["brightness"], 20)
        self.assertTrue(r_mov["state"]["tv"]["power"])
        self.assertEqual(r_mov["state"]["ac"]["temperature"], 23)

        r_gn = self.client.post("/api/command", json={"text": "Billa good night"}).get_json()
        self.assertFalse(r_gn["state"]["light"]["power"])
        self.assertFalse(r_gn["state"]["tv"]["power"])
        self.assertTrue(r_gn["state"]["fan"]["sleep"])

        # 3. Voice Countdown Timers
        r_t1 = self.client.post("/api/command", json={"text": "Billa 10 second ka timer lagao"}).get_json()
        self.assertEqual(r_t1["intent"]["device"], "timer")
        self.assertEqual(r_t1["intent"]["action"], "start")
        self.assertEqual(r_t1["intent"]["params"]["seconds"], 10)

        r_t2 = self.client.post("/api/command", json={"text": "Billa timer cancel karo"}).get_json()
        self.assertEqual(r_t2["intent"]["device"], "timer")
        self.assertEqual(r_t2["intent"]["action"], "cancel")

    def test_mobile_account_signup_then_login_flow(self):
        # Manifest & Service Worker should load cleanly
        self.assertEqual(self.client.get("/manifest.json").status_code, 200)
        self.assertEqual(self.client.get("/sw.js").status_code, 200)
        self.assertEqual(self.client.get("/api/mobile/info").status_code, 200)

        # Logout and verify unauthenticated access redirects to /login and blocks API
        self.client.post("/api/auth/logout")
        home_r = self.client.get("/")
        self.assertEqual(home_r.status_code, 302)
        self.assertIn("/login", home_r.headers.get("Location", ""))
        login_page = self.client.get("/login")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn(b"Create Account", login_page.data)
        self.assertEqual(self.client.post("/api/command", json={"text": "Billa fan on"}).status_code, 401)

        # Login with unregistered mobile number must fail until account is created
        bad_login = self.client.post("/api/auth/login", json={"mobile": "9123456789"})
        self.assertEqual(bad_login.status_code, 404)
        self.assertTrue(bad_login.get_json()["needs_register"])

        # Invalid mobile number rejected
        self.assertEqual(self.client.post("/api/auth/register", json={"mobile": "12345"}).status_code, 400)

        # Create account first (does NOT auto-login; requires explicit login next)
        reg = self.client.post("/api/auth/register", json={"name": "Bhai", "mobile": "+91 91234-56789"})
        self.assertEqual(reg.status_code, 201)
        self.assertEqual(reg.get_json()["user"]["mobile"], "9123456789")
        self.assertFalse(self.client.get("/api/auth/status").get_json()["authenticated"])

        # Duplicate registration rejected
        self.assertEqual(self.client.post("/api/auth/register", json={"mobile": "9123456789"}).status_code, 409)

        # Now login with mobile number only -> succeeds and unlocks dashboard
        ok_login = self.client.post("/api/auth/login", json={"mobile": "9123456789"})
        self.assertEqual(ok_login.status_code, 200)
        self.assertTrue(ok_login.get_json()["authenticated"])
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_https_cert_generation(self):
        cert = os.path.join(self.tmpdir.name, "c.pem")
        key = os.path.join(self.tmpdir.name, "k.pem")
        meta = os.path.join(self.tmpdir.name, "m.txt")
        c_out, k_out, ips = ensure_https_cert(cert, key, meta)
        self.assertTrue(os.path.exists(c_out))
        self.assertTrue(os.path.exists(k_out))
        self.assertIsInstance(ips, list)

    def test_trilingual_language_parity(self):
        cases = [
            # Bhojpuri (Roman & Devanagari)
            ("बिल्ला पंखा चालू करा", "bhojpuri", "fan", "on", "मालिक"),
            ("बिल्ला पंखा चालू कर दा", "bhojpuri", "fan", "on", "मालिक"),
            ("बिल्ला पंखा के स्पीड बढ़ा दा", "bhojpuri", "fan", "speed_up", "मालिक"),
            ("बिल्ला टीवी बंद कर दा", "bhojpuri", "tv", "off", "मालिक"),
            ("Billa TV ke awaaz badha da", "bhojpuri", "tv", "volume_up", "मालिक"),
            ("बिल्ला का हाल बा", "bhojpuri", "assistant", "greet", "प्रणाम मालिक"),
            # Hindi (Roman & Devanagari)
            ("बिल्ला एसी 25 डिग्री कर दो", "hindi", "ac", "set_temp", "डिग्री सेट कर दिया है"),
            ("बिल्ला पंखा बंद करो", "hindi", "fan", "off", "बंद कर दिया है"),
            ("बिल्ला पंखा चालू करो", "hindi", "fan", "on", "चालू कर दिया है"),
            ("Billa pankha thoda tez karo", "hindi", "fan", "speed_up", "स्पीड"),
            # English
            ("Hey Billa turn off the TV", "english", "tv", "off", "TV has been turned OFF"),
            ("Hey Billa turn on the TV", "english", "tv", "on", "TV is now ON"),
            ("Billa set AC to 21", "english", "ac", "set_temp", "21°C"),
            ("Billa increase fan speed", "english", "fan", "speed_up", "Fan speed set to"),
        ]
        for text, exp_lang, exp_dev, exp_act, exp_reply_sub in cases:
            r = self.client.post("/api/command", json={"text": text})
            self.assertEqual(r.status_code, 200, text)
            data = r.get_json()
            self.assertEqual(data["intent"]["language"], exp_lang, f"Lang mismatch for: {text} -> {data}")
            self.assertEqual(data["intent"]["device"], exp_dev, f"Dev mismatch for: {text} -> {data}")
            self.assertEqual(data["intent"]["action"], exp_act, f"Act mismatch for: {text} -> {data}")
            self.assertIn(exp_reply_sub, data["reply"], f"Reply mismatch for: {text} -> {data['reply']}")

        # Verify wake-only remembers last spoken language (after Bhojpuri command -> Bhojpuri wake reply)
        self.client.post("/api/command", json={"text": "बिल्ला पंखा चालू करा"})
        wake_bho = self.client.post("/api/command", json={"text": "बिल्ला"}).get_json()
        self.assertEqual(wake_bho["intent"]["language"], "bhojpuri")
        self.assertIn("हाँ मालिक? बोलिए!", wake_bho["reply"])

    def test_stt_resilience_alternatives_and_context(self):
        # 1. Top-5 STT alternatives rescue misheard primary transcript
        r_alt = self.client.post(
            "/api/command",
            json={
                "text": "पीला पंखा",
                "alternatives": ["पीला पंखा", "बिल्ला पंखा चालू करा"],
            },
        ).get_json()
        self.assertEqual(r_alt["intent"]["device"], "fan")
        self.assertEqual(r_alt["intent"]["action"], "on")
        self.assertEqual(r_alt["intent"]["language"], "bhojpuri")

        # 2. Chrome hi-IN Devanagari English numbers & STT spellings
        r_fan = self.client.post("/api/command", json={"text": "बिल्ला फेन स्पीड फोर कर दो"}).get_json()
        self.assertEqual(r_fan["intent"]["device"], "fan")
        self.assertEqual(r_fan["intent"]["action"], "set_speed")
        self.assertEqual(r_fan["state"]["fan"]["speed"], 4)

        r_ac = self.client.post("/api/command", json={"text": "बिल्ला ऐसी ट्वेंटी फोर पे कर दा"}).get_json()
        self.assertEqual(r_ac["intent"]["device"], "ac")
        self.assertEqual(r_ac["state"]["ac"]["temperature"], 24)

        r_tv = self.client.post("/api/command", json={"text": "बिल्ला टी वी म्यूट कर दा"}).get_json()
        self.assertEqual(r_tv["intent"]["device"], "tv")
        self.assertTrue(r_tv["state"]["tv"]["muted"])

        # 3. Context follow-up ("thoda badha do" after TV applies to TV volume_up!)
        r_ctx = self.client.post("/api/command", json={"text": "थोड़ा बढ़ा दो"}).get_json()
        self.assertEqual(r_ctx["intent"]["device"], "tv")
        self.assertEqual(r_ctx["intent"]["action"], "volume_up")

        # 4. Hindi verb "कर दो" must NOT be mistaken for number 2
        r_on = self.client.post("/api/command", json={"text": "बिल्ला पंखा चालू कर दो"}).get_json()
        self.assertEqual(r_on["intent"]["device"], "fan")
        self.assertEqual(r_on["intent"]["action"], "on")
        r_sp2 = self.client.post("/api/command", json={"text": "बिल्ला पंखा स्पीड दो पर कर दो"}).get_json()
        self.assertEqual(r_sp2["intent"]["device"], "fan")
        self.assertEqual(r_sp2["intent"]["action"], "set_speed")
        self.assertEqual(r_sp2["intent"]["params"]["speed"], 2)

    def test_multi_room_and_plug_geyser(self):
        # 1. Room-scoped voice command updates Hall light without touching Bedroom light
        r_hall = self.client.post("/api/command", json={"text": "Billa hall ki light on kar da"}).get_json()
        self.assertTrue(r_hall["ok"])
        self.assertTrue(r_hall["state"]["rooms"]["hall"]["light"]["power"])
        self.assertFalse(r_hall["state"]["rooms"]["bedroom"]["light"]["power"])

        # 2. Explicit room switch changes active room + top-level state mirrors
        r_sw = self.client.post("/api/room/select", json={"room": "hall"}).get_json()
        self.assertEqual(r_sw["active_room"], "hall")
        self.assertTrue(r_sw["state"]["light"]["power"])
        self.client.post("/api/room/select", json={"room": "bedroom"})
        self.assertFalse(billa_app.hub.state["light"]["power"])

        # 3. Smart Plug / Geyser / Motor voice control + Tasmota driver
        r_geyser = self.client.post("/api/command", json={"text": "Billa geyser on kar da"}).get_json()
        self.assertEqual(r_geyser["intent"]["device"], "plug")
        self.assertTrue(r_geyser["state"]["plug"]["power"])

        self.client.post("/api/config/plug", json={"driver": "tasmota", "tasmota_url": "http://192.168.1.88"})
        with patch("home_bridges.requests.get") as mock_get:
            mock_get.return_value.raise_for_status = lambda: None
            r_off = self.client.post("/api/command", json={"text": "Billa water motor off kar do"}).get_json()
            self.assertEqual(r_off["intent"]["device"], "plug")
            self.assertFalse(r_off["state"]["plug"]["power"])
            self.assertEqual(r_off["execution"]["plug"]["cmnd"], "Power Off")

    def test_tv_play_media_and_broadlink_ir_tv(self):
        # 1. YouTube song search intent
        r_song = self.client.post("/api/command", json={"text": "Billa TV par Kesariya song bajao"}).get_json()
        self.assertEqual(r_song["intent"]["device"], "tv")
        self.assertEqual(r_song["intent"]["action"], "play_media")
        self.assertEqual(r_song["intent"]["params"]["query"], "Kesariya")
        self.assertEqual(r_song["state"]["tv"]["media_query"], "Kesariya")

        # 2. Pure "YouTube kholo" remains open_app
        r_app = self.client.post("/api/command", json={"text": "Billa TV par YouTube kholo"}).get_json()
        self.assertEqual(r_app["intent"]["action"], "open_app")
        self.assertEqual(r_app["intent"]["params"]["app"], "YouTube")

        # 3. Broadlink IR TV fallback when tv_* slots are learned
        self.client.post("/api/device/control", json={"device": "tv", "action": "off"})
        self.client.post("/api/config/broadlink", json={"host": "192.168.1.50", "enabled": True})
        billa_app.hub.ir_client.codes = {"tv_on": "TVON==", "tv_vol_up": "TVVU=="}
        with patch.object(billa_app.hub.ir_client, "send_slot", return_value=True) as mock_ir:
            r_tv = self.client.post("/api/command", json={"text": "Billa TV chalu kar da"}).get_json()
            self.assertEqual(r_tv["execution"]["tv"]["target"], "broadlink_ir")
            mock_ir.assert_called_with("tv_on", host="192.168.1.50")

    def test_voice_brain_weather_jokes_math_ai(self):
        # 1. Joke, Shayari, Date, Math
        r_joke = self.client.post("/api/command", json={"text": "Billa ek joke sunao"}).get_json()
        self.assertEqual(r_joke["intent"]["action"], "joke")
        self.assertGreater(len(r_joke["reply"]), 10)

        r_sh = self.client.post("/api/command", json={"text": "Billa ek shayari sunao"}).get_json()
        self.assertEqual(r_sh["intent"]["action"], "shayari")

        r_dt = self.client.post("/api/command", json={"text": "Billa aaj kaun sa din hai"}).get_json()
        self.assertEqual(r_dt["intent"]["action"], "date")

        r_math = self.client.post("/api/command", json={"text": "Billa 15 plus 27 kitna hoga"}).get_json()
        self.assertEqual(r_math["intent"]["action"], "math")
        self.assertIn("42", r_math["reply"])

        # 2. Weather (mocked Open-Meteo geocoding + forecast)
        geo_resp = unittest.mock.MagicMock()
        geo_resp.json.return_value = {"results": [{"name": "Patna", "latitude": 25.6, "longitude": 85.1}]}
        wx_resp = unittest.mock.MagicMock()
        wx_resp.json.return_value = {"current": {"temperature_2m": 31.4, "relative_humidity_2m": 62, "wind_speed_10m": 8.2, "weather_code": 0}}
        with patch("assistant_brain.requests.get", side_effect=[geo_resp, wx_resp]):
            r_wx = self.client.post("/api/command", json={"text": "Billa Patna ka mausam batao"}).get_json()
            self.assertEqual(r_wx["intent"]["action"], "weather")
            self.assertIn("31", r_wx["reply"])
            self.assertIn("Patna", r_wx["reply"])

        # 3. Optional AI Brain fallback when API key is configured
        self.client.post("/api/config/ai", json={"provider": "gemini", "api_key": "fake-key", "city": "Patna"})
        ai_resp = unittest.mock.MagicMock()
        ai_resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "Chhath Puja Bihar ka pramukh parv hai."}]}}]}
        with patch("assistant_brain.requests.post", return_value=ai_resp):
            r_ai = self.client.post("/api/command", json={"text": "Billa Chhath Puja ke bare me batao"}).get_json()
            self.assertEqual(r_ai["intent"]["action"], "ai_query")
            self.assertIn("Chhath Puja", r_ai["reply"])

    def test_delayed_actions_daily_schedules_and_custom_scenes(self):
        # 1. Delayed device action ("5 second baad fan band kar da") executes via scheduler
        self.client.post("/api/command", json={"text": "Billa fan chalu kar da"})
        self.assertTrue(billa_app.hub.state["fan"]["power"])

        r_del = self.client.post("/api/command", json={"text": "Billa 5 second baad fan band kar da"}).get_json()
        self.assertEqual(r_del["intent"]["device"], "delayed")
        self.assertEqual(len(r_del["delayed_tasks"]), 1)

        # Bare countdown timer stays device="timer"
        r_tmr = self.client.post("/api/command", json={"text": "Billa 10 second ka timer lagao"}).get_json()
        self.assertEqual(r_tmr["intent"]["device"], "timer")

        # Fast-forward delayed task execution
        with billa_app.hub.scheduler._lock:
            billa_app.hub.scheduler.delayed_tasks[0]["execute_at"] = 0
        ran = billa_app.hub.scheduler.tick(billa_app.hub.config.get("schedules", []))
        self.assertEqual(len(ran), 1)
        self.assertFalse(billa_app.hub.state["fan"]["power"])

        # 2. Daily HH:MM Schedule executes once per day at matching HH:MM
        from datetime import datetime as _dt
        now_hhmm = _dt.now().strftime("%H:%M")
        r_sc = self.client.post(
            "/api/schedules",
            json={"time": now_hhmm, "room": "bedroom", "device": "light", "action": "on"},
        )
        self.assertEqual(r_sc.status_code, 200)
        billa_app.hub.scheduler.tick(billa_app.hub.config.get("schedules", []))
        self.assertTrue(billa_app.hub.state["light"]["power"])
        # Turn light off and tick again in same minute -> must not re-fire today
        billa_app.hub.execute_intent({"device": "light", "action": "off", "params": {}})
        billa_app.hub.scheduler.tick(billa_app.hub.config.get("schedules", []))
        self.assertFalse(billa_app.hub.state["light"]["power"])

        # 3. Custom Scene create & voice trigger
        r_cs = self.client.post(
            "/api/scenes/custom",
            json={
                "name": "Study Mode",
                "steps": [
                    {"device": "light", "action": "on", "params": {}},
                    {"device": "tv", "action": "off", "params": {}},
                ],
            },
        )
        self.assertEqual(r_cs.status_code, 200)
        r_run = self.client.post("/api/command", json={"text": "Billa study mode"}).get_json()
        self.assertEqual(r_run["intent"]["device"], "scene")
        self.assertTrue(r_run["state"]["light"]["power"])
        self.assertFalse(r_run["state"]["tv"]["power"])

    def test_tv_entertainment_case2_channels_touchpad_typing_kids_lock_ott(self):
        # 1. Favorite channel name voice mapping (without even saying "TV") + custom saved channel
        r_sab = self.client.post("/api/command", json={"text": "Billa Sony Sab laga da"}).get_json()
        self.assertEqual(r_sab["intent"]["device"], "tv")
        self.assertEqual(r_sab["intent"]["action"], "set_channel")
        self.assertEqual(r_sab["state"]["tv"]["channel"], 110)
        self.assertEqual(r_sab["state"]["tv"]["channel_name"], "Sony Sab")

        # Add custom channel via API and trigger it by voice
        r_add = self.client.post("/api/tv/channels", json={"name": "Sanskar TV", "channel": 909})
        self.assertEqual(r_add.status_code, 200)
        r_cust = self.client.post("/api/command", json={"text": "Billa Sanskar TV lagao"}).get_json()
        self.assertEqual(r_cust["intent"]["device"], "tv")
        self.assertEqual(r_cust["state"]["tv"]["channel"], 909)

        # 2. Direct TV keyboard typing & Touchpad D-Pad (with ADB mock)
        billa_app.hub.config["android_tv"].update({"enabled": True, "host": "192.168.1.55", "port": 5555})
        billa_app.hub.android_tv.configure("192.168.1.55", 5555)
        cmds = []

        def fake_shell(cmd):
            cmds.append(cmd)
            return "Starting: Intent { ... }"

        with patch.object(billa_app.hub.android_tv, "shell", side_effect=fake_shell):
            r_type = self.client.post("/api/command", json={"text": "Billa TV pe type karo Tarak Mehta"}).get_json()
            self.assertEqual(r_type["intent"]["action"], "type_text")
            self.assertEqual(r_type["state"]["tv"]["last_typed_text"], "Tarak Mehta")
            self.assertTrue(any("input text Tarak%sMehta" in c for c in cmds))

            # OTT Deep Search (Hotstar / Netflix / JioCinema)
            r_ott = self.client.post("/api/command", json={"text": "Billa Hotstar par India match chalao"}).get_json()
            self.assertEqual(r_ott["intent"]["action"], "play_media")
            self.assertEqual(r_ott["intent"]["params"]["app"], "Hotstar")
            self.assertIn("India match", r_ott["intent"]["params"]["query"])
            self.assertTrue(any("hotstar.com" in c for c in cmds))

            # Touchpad D-Pad action
            r_pad = self.client.post("/api/device/control", json={"device": "tv", "action": "dpad_right"}).get_json()
            self.assertTrue(r_pad["ok"])
            self.assertTrue(any("input keyevent 22" in c for c in cmds))

        # 3. Screen-Time / Kids Lock blocks TV ON/Apps until unlocked, plus delayed 1h TV Lock
        billa_app.hub.config["android_tv"]["enabled"] = False
        r_lock = self.client.post("/api/command", json={"text": "Billa TV kids lock kar da"}).get_json()
        self.assertTrue(r_lock["state"]["tv"]["kids_lock"])
        self.assertFalse(r_lock["state"]["tv"]["power"])

        r_blocked = self.client.post("/api/command", json={"text": "Billa TV chalu kar da"}).get_json()
        self.assertTrue(r_blocked["execution"].get("tv_locked"))
        self.assertFalse(r_blocked["state"]["tv"]["power"])
        self.assertIn("Kids Lock", r_blocked["reply"])

        r_unlock = self.client.post("/api/command", json={"text": "Billa TV unlock kar da"}).get_json()
        self.assertFalse(r_unlock["state"]["tv"]["kids_lock"])

        # Delayed TV Lock ("30 minute baad TV lock kar da")
        r_dlock = self.client.post("/api/command", json={"text": "Billa 30 minute baad TV lock kar da"}).get_json()
        self.assertEqual(r_dlock["intent"]["device"], "delayed")
        self.assertEqual(r_dlock["intent"]["params"]["target_device"], "tv")
        self.assertEqual(r_dlock["intent"]["params"]["target_action"], "lock")

    def test_bugfix_regressions_all_9(self):
        # 1 & 9. Kids Lock blocks "all on" AND mentions lock note inside scene reply
        self.client.post("/api/command", json={"text": "Billa TV kids lock kar da"})
        r_all = self.client.post("/api/command", json={"text": "Billa sab chalu kar da"}).get_json()
        self.assertFalse(r_all["state"]["tv"]["power"])
        self.assertTrue(r_all["state"]["fan"]["power"])
        self.assertIn("Kids Lock", r_all["reply"])

        r_mov = self.client.post("/api/command", json={"text": "Billa movie mode"}).get_json()
        self.assertFalse(r_mov["state"]["tv"]["power"])
        self.assertIn("Kids Lock", r_mov["reply"])
        self.client.post("/api/command", json={"text": "Billa TV unlock kar da"})

        # 2. Custom Scene triggered even with "chalu kar da" (not hijacked by Bare-Action Fallback!)
        self.client.post(
            "/api/scenes/custom",
            json={"name": "Morning Study", "steps": [{"device": "light", "action": "on", "params": {}}]},
        )
        r_cs = self.client.post("/api/command", json={"text": "Billa morning study chalu kar da"}).get_json()
        self.assertEqual(r_cs["intent"]["device"], "scene")
        self.assertTrue(r_cs["state"]["light"]["power"])
        self.assertIn("Morning Study", r_cs["reply"])

        # 3. OTT search with "lagao" AND OTT close ("Netflix band kar do")
        r_nf_q = parse_intent("Billa Netflix par Mirzapur lagao")
        self.assertEqual(r_nf_q["action"], "play_media")
        self.assertEqual(r_nf_q["params"]["app"], "Netflix")
        self.assertEqual(r_nf_q["params"]["query"], "Mirzapur")

        r_nf_off = parse_intent("Billa Netflix band kar do")
        self.assertEqual(r_nf_off["device"], "tv")
        self.assertEqual(r_nf_off["action"], "off")

        r_mute_vol = parse_intent("Billa TV ki awaaz band kar da")
        self.assertEqual(r_mute_vol["device"], "tv")
        self.assertEqual(r_mute_vol["action"], "mute")

        # 4. Romanized math ("guna", "bhaag")
        r_mul = self.client.post("/api/command", json={"text": "Billa 25 guna 4 kitna hoga"}).get_json()
        self.assertIn("100", r_mul["reply"])

        # 5. Prefix & suffix TV keyboard typing
        for txt_cmd, exp in [
            ("Billa TV par Arijit Singh likho", "Arijit Singh"),
            ("Billa TV search box me comedy video type karo", "comedy video"),
        ]:
            parsed = parse_intent(txt_cmd)
            self.assertEqual(parsed["action"], "type_text", txt_cmd)
            self.assertEqual(parsed["params"]["text"], exp)

        # 6. Geyser/Plug timer turns plug ON and schedules delayed OFF
        r_gt = self.client.post("/api/command", json={"text": "Billa geyser me 15 minute ka timer lagao"}).get_json()
        self.assertEqual(r_gt["intent"]["device"], "delayed")
        self.assertEqual(r_gt["intent"]["params"]["target_device"], "plug")
        self.assertEqual(r_gt["intent"]["params"]["target_action"], "off")
        self.assertTrue(r_gt["state"]["plug"]["power"])
        self.assertGreaterEqual(len(r_gt["delayed_tasks"]), 1)

        # 7. Weather city "<City> me barish hogi kya" extracts city without matching "aaj"
        self.assertEqual(parse_intent("Billa Patna me barish hogi kya")["params"]["city"], "Patna")
        self.assertEqual(parse_intent("Billa aaj ka weather kaisa hai")["params"]["city"], "")

        # 8. Broadlink IR TV set_channel sends digits when tv_0..tv_9 slots exist
        self.client.post("/api/config/broadlink", json={"host": "192.168.1.50", "enabled": True})
        billa_app.hub.ir_client.codes = {"tv_on": "O", "tv_1": "1", "tv_0": "0", "tv_enter": "E"}
        with patch.object(billa_app.hub.ir_client, "send_slot", return_value=True) as mock_ir:
            r_ch = self.client.post("/api/command", json={"text": "Billa Sony Sab laga da"}).get_json()
            self.assertEqual(r_ch["execution"]["tv"]["target"], "broadlink_ir")
            self.assertEqual(r_ch["execution"]["tv"]["channel"], "110")
            self.assertEqual(mock_ir.call_count, 4)

    def test_regression_round2_scheduler_math_plug_fallback_room_modes(self):
        # 1. Scheduler: 2nd schedule added for SAME HH:MM executes independently, and history uses label
        from datetime import datetime as _dt
        hhmm = _dt.now().strftime("%H:%M")
        self.client.post("/api/schedules", json={"time": hhmm, "room": "bedroom", "device": "light", "action": "on", "label": "Bed Light"})
        billa_app.hub.scheduler.tick(billa_app.hub.config.get("schedules", []))
        self.assertTrue(billa_app.hub.state["rooms"]["bedroom"]["light"]["power"])
        self.client.post("/api/schedules", json={"time": hhmm, "room": "kitchen", "device": "light", "action": "on", "label": "Kit Light"})
        billa_app.hub.scheduler.tick(billa_app.hub.config.get("schedules", []))
        self.assertTrue(billa_app.hub.state["rooms"]["kitchen"]["light"]["power"])
        self.assertIn("Kit Light", billa_app.hub.state["history"][0]["user"])

        # 2. Romanized math: ghata & bhag
        r_sub = self.client.post("/api/command", json={"text": "Billa 45 ghata 15"}).get_json()
        self.assertEqual(r_sub["intent"]["action"], "math")
        self.assertIn("30", r_sub["reply"])
        r_div = self.client.post("/api/command", json={"text": "Billa 50 bhag 2"}).get_json()
        self.assertEqual(r_div["intent"]["action"], "math")
        self.assertIn("25", r_div["reply"])

        # 3. Bare speed_down after plug does NOT send invalid plug:speed_down
        self.client.post("/api/command", json={"text": "Billa geyser on karo"})
        r_kam = self.client.post("/api/command", json={"text": "thoda kam kar do"}).get_json()
        self.assertEqual(r_kam["intent"]["device"], "fan")
        self.assertEqual(r_kam["intent"]["action"], "speed_down")

        # 4. Multi-room driver mode badges sync across rooms
        self.client.post("/api/config/fan", json={"driver": "tasmota", "tasmota_url": "http://192.168.1.40"})
        r_hall = self.client.post("/api/room/select", json={"room": "hall"}).get_json()
        self.assertEqual(r_hall["state"]["fan"]["mode"], "tasmota")

        # 5. Malformed numeric payloads return HTTP 400 cleanly (never HTTP 500)
        r_bad_del = self.client.post("/api/timers/delayed", json={"device": "plug", "action": "off", "seconds": "abc"})
        self.assertEqual(r_bad_del.status_code, 400)
        r_bad_port = self.client.post("/api/config/android_tv", json={"host": "192.168.1.55", "port": "bad", "enabled": False})
        self.assertEqual(r_bad_port.status_code, 400)

        # 6. Round 3 regressions: reject nested scene loops, invalid device params, boolean TV channel
        r_loop_sc = self.client.post("/api/scenes/custom", json={"name": "LoopScene", "steps": [{"device": "scene", "action": "loopscene", "params": {}}]})
        self.assertEqual(r_loop_sc.status_code, 400)
        for bad_dev in [
            {"device": "fan", "action": "set_speed", "params": {"speed": "abc"}},
            {"device": "ac", "action": "set_temp", "params": {"temperature": "hot"}},
            {"device": "tv", "action": "set_volume", "params": {"volume": None}},
            {"device": "tv", "action": "set_channel", "params": {"channel": "bad"}},
            {"device": "light", "action": "set_brightness", "params": {"brightness": "NaN"}},
            {"device": "fan", "action": "on", "params": ["x"]},
        ]:
            self.assertEqual(self.client.post("/api/device/control", json=bad_dev).status_code, 400)
        self.assertEqual(self.client.post("/api/tv/channels", json={"name": "BoolCh", "channel": True}).status_code, 400)

        # 7. Round 4 regressions: non-dict JSON bodies ([1,2,3], "str") never 500 across POST endpoints
        for ep in [
            "/api/command", "/api/device/control", "/api/room/select",
            "/api/schedules", "/api/scenes/custom", "/api/tv/channels",
            "/api/timers/delayed", "/api/config/preferences",
            "/api/auth/register", "/api/auth/login",
        ]:
            self.assertLess(self.client.post(ep, json=[1, 2, 3]).status_code, 500, ep)
        self.assertEqual(
            self.client.post("/api/schedules", json={"time": "09:00", "device": "fan", "action": "on", "params": ["bad"]}).status_code,
            400,
        )

        # 8. Round 5 regressions: built-in TV channel override, AC/Fan range clamping, signed negative math
        self.client.post("/api/config/fan", json={"driver": "simulator"})
        self.client.post("/api/tv/channels", json={"name": "Sony Sab", "channel": 222})
        r_ov = self.client.post("/api/command", json={"text": "Billa Sony Sab laga da"}).get_json()
        self.assertEqual(r_ov["state"]["tv"]["channel"], 222)

        r_ac_low = self.client.post("/api/command", json={"text": "Billa AC 10 degree par kar do"}).get_json()
        self.assertEqual(r_ac_low["state"]["ac"]["temperature"], 16)
        r_ac_high = self.client.post("/api/command", json={"text": "Billa AC 40 degree par kar do"}).get_json()
        self.assertEqual(r_ac_high["state"]["ac"]["temperature"], 30)
        r_fan_hi = self.client.post("/api/command", json={"text": "Billa speed 9 kar do"}).get_json()
        self.assertEqual(r_fan_hi["state"]["fan"]["speed"], 6)
        r_neg = self.client.post("/api/command", json={"text": "Billa -5 + 10"}).get_json()
        self.assertIn("5", r_neg["reply"])
        self.assertNotIn("15", r_neg["reply"])

        # 9. Already-ON / Already-OFF replies & Location temperature queries
        self.client.post("/api/command", json={"text": "Billa pankha chalu kar da"})
        r_dup_on = self.client.post("/api/command", json={"text": "Billa pankha chalu kar da"}).get_json()
        self.assertTrue(r_dup_on["execution"].get("already_on"))
        self.assertIn("पहिले से ही चालू", r_dup_on["reply"])

        self.client.post("/api/command", json={"text": "Hey Billa turn off the light"})
        r_dup_off = self.client.post("/api/command", json={"text": "Hey Billa turn off the light"}).get_json()
        self.assertTrue(r_dup_off["execution"].get("already_off"))
        self.assertIn("already OFF", r_dup_off["reply"])

        for q_txt, exp_city in [
            ("Billa Patna ka temperature kitna hai", "Patna"),
            ("Billa Delhi temperature batao", "Delhi"),
            ("बिल्ला पटना का तापमान बताओ", "Patna"),
            ("What is the temperature in New York", "New York"),
        ]:
            pq = parse_intent(q_txt)
            self.assertEqual(pq["device"], "assistant", q_txt)
            self.assertEqual(pq["action"], "weather", q_txt)
            self.assertEqual(pq["params"]["city"], exp_city, q_txt)

        # Explicit AC temperature still targets AC!
        p_ac_t = parse_intent("Billa AC 23 temperature kar do")
        self.assertEqual(p_ac_t["device"], "ac")
        self.assertEqual(p_ac_t["action"], "set_temp")

        # 10. Bhojpuri detection across common spoken forms, STT alternatives, and sticky session
        for bho_phrase in [
            "Billa light baar da",
            "Billa tv chalu kar diha",
            "Billa ek go chutkula sunawa",
            "बिल्ला पटना के तापमान बता द",
            "बिल्ला तनी पंखा तेज कर दीं",
        ]:
            rb = self.client.post("/api/command", json={"text": bho_phrase}).get_json()
            self.assertEqual(rb["intent"]["language"], "bhojpuri", f"Failed Bhojpuri on: {bho_phrase} -> {rb}")

        # STT candidate #1 autocorrected to Hindi "कर दो" while #2 has Bhojpuri "कर द" -> keeps Bhojpuri!
        rb_alt = self.client.post(
            "/api/command",
            json={"text": "बिल्ला एसी 22 डिग्री कर दो", "alternatives": ["बिल्ला एसी 22 डिग्री कर दो", "बिल्ला एसी 22 डिग्री कर द"]},
        ).get_json()
        self.assertEqual(rb_alt["intent"]["language"], "bhojpuri")

        # Sticky Bhojpuri session stays Bhojpuri on neutral Devanagari follow-up ("बिल्ला मूवी मोड")
        rb_sticky = self.client.post("/api/command", json={"text": "बिल्ला मूवी मोड"}).get_json()
        self.assertEqual(rb_sticky["intent"]["language"], "bhojpuri")
        self.assertIn("मालिक", rb_sticky["reply"])

    def test_round7_room_switching_date_and_handsfree_language_lock(self):
        # 1. Voice room navigation ("बिल्ला हॉल में चला", "Billa hall me chalo", "बिल्ला बेडरूम में चला दा")
        r_hall = self.client.post("/api/command", json={"text": "बिल्ला हॉल में चला"}).get_json()
        self.assertEqual(r_hall["intent"]["device"], "room")
        self.assertEqual(r_hall["intent"]["language"], "bhojpuri")
        self.assertEqual(r_hall["state"]["active_room"], "hall")

        r_bed = self.client.post("/api/command", json={"text": "बिल्ला बेडरूम में चला दा"}).get_json()
        self.assertEqual(r_bed["intent"]["device"], "room")
        self.assertEqual(r_bed["intent"]["language"], "bhojpuri")
        self.assertEqual(r_bed["state"]["active_room"], "bedroom")

        r_chalo = self.client.post("/api/command", json={"text": "Billa hall me chalo"}).get_json()
        self.assertEqual(r_chalo["intent"]["device"], "room")
        self.assertEqual(r_chalo["intent"]["language"], "hindi")
        self.assertEqual(r_chalo["state"]["active_room"], "hall")

        # 2. Room-named custom scene ("Hall Chill") executes instead of getting swallowed by room_only!
        self.client.post("/api/scenes/custom", json={"name": "Hall Chill", "steps": [{"device": "light", "action": "on", "params": {}}]})
        r_hcs = self.client.post("/api/command", json={"text": "Billa hall chill"}).get_json()
        self.assertEqual(r_hcs["intent"]["device"], "scene")
        self.assertTrue(r_hcs["state"]["rooms"]["hall"]["light"]["power"])
        self.assertFalse(r_hcs["state"]["rooms"]["bedroom"]["light"]["power"])

        # 3. Bhojpuri Romanized date ("Billa aaj kaun din ba")
        r_dt = self.client.post("/api/command", json={"text": "Billa aaj kaun din ba"}).get_json()
        self.assertEqual(r_dt["intent"]["action"], "date")
        self.assertEqual(r_dt["intent"]["language"], "bhojpuri")
        self.assertIn("मालिक", r_dt["reply"])

        # 4. Delayed timer voice cancel also clears backend scheduled tasks
        self.client.post("/api/command", json={"text": "Billa 10 second baad fan band kar da"})
        r_can = self.client.post("/api/command", json={"text": "Billa timer cancel kar da"}).get_json()
        self.assertEqual(len(r_can["delayed_tasks"]), 0)

        # 5. Handsfree voice language lock ("Bhojpuri me jawab do" / "Hindi me baat karo" / "Speak in English" / "Auto")
        r_sw_bho = self.client.post("/api/command", json={"text": "Billa Bhojpuri me jawab do"}).get_json()
        self.assertEqual(r_sw_bho["reply_lang"], "bhojpuri")
        self.assertIn("भोजपुरी", r_sw_bho["reply"])
        # Even speaking an English command now MUST reply in Bhojpuri!
        r_eng_in_bho = self.client.post("/api/command", json={"text": "Hey Billa turn on bedroom fan"}).get_json()
        self.assertEqual(r_eng_in_bho["intent"]["language"], "bhojpuri")
        self.assertIn("मालिक", r_eng_in_bho["reply"])

        # Lock to Hindi via voice while previously locked in Bhojpuri!
        r_sw_hin = self.client.post("/api/command", json={"text": "Billa Hindi me baat karo", "reply_lang": "bhojpuri"}).get_json()
        self.assertEqual(r_sw_hin["reply_lang"], "hindi")
        r_eng_in_hin = self.client.post("/api/command", json={"text": "Hey Billa turn on the AC"}).get_json()
        self.assertEqual(r_eng_in_hin["intent"]["language"], "hindi")
        self.assertIn("चालू कर दिया", r_eng_in_hin["reply"])

        # Lock to English via voice
        r_sw_eng = self.client.post("/api/command", json={"text": "Billa speak in English", "reply_lang": "hindi"}).get_json()
        self.assertEqual(r_sw_eng["reply_lang"], "english")
        r_bho_in_eng = self.client.post("/api/command", json={"text": "बिल्ला लाइट बार द"}).get_json()
        self.assertEqual(r_bho_in_eng["intent"]["language"], "english")

        # UI room select returns translated reply
        r_ui_room = self.client.post("/api/room/select", json={"room": "kitchen", "reply_lang": "bhojpuri"}).get_json()
        self.assertIn("किचन", r_ui_room["reply"])
        self.assertIn("मालिक", r_ui_room["reply"])

        # Reset back to Auto language mode
        r_sw_auto = self.client.post("/api/command", json={"text": "Billa auto language mode", "reply_lang": "english"}).get_json()
        self.assertEqual(r_sw_auto["reply_lang"], "auto")


if __name__ == "__main__":
    unittest.main(verbosity=2)
