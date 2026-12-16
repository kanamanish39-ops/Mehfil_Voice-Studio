from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pydub import AudioSegment
from pydub.generators import Sine

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import EXPORTS_DIR, FFMPEG_PATH, OUTPUT_STATIC_DIR, STATIC_DIR
from backend.compilation_builder import export_compilation_mp4
from backend.reel_exporter import export_reel_mp4
from backend.services.auth_guard import NO_STORE_HEADERS
from backend.services.crypto_service import encrypt_secret
from backend.services.growth_engine import (
    CONTENT_BUCKETS,
    WHATSAPP_CHANNEL_FUNNEL_LINE,
    build_growth_caption_pack,
    build_whatsapp_status_copy_text,
    format_challenge_pill,
    format_youtube_chapters,
    strip_urls_for_facebook_group,
)
from backend.services.instagram_service import create_session_token, publish_to_instagram
from backend.services.r2_storage import build_user_r2_key, opaque_user_hash, prepare_branded_card_image
from backend.services.supabase_service import (
    delete_creator_by_profile_id,
    update_creator_facebook_page,
    upsert_instagram_creator,
)
from backend.services.whatsapp_service import publish_whatsapp_channel_growth
from backend.services.youtube_service import publish_youtube_short
import main as app_main


def _make_jpeg_bytes_with_exif(width: int = 800, height: int = 800) -> bytes:
    img = Image.new("RGB", (width, height), color=(239, 229, 214))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, width - 40, height - 40], outline=(154, 52, 18), width=6)
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMake"
    exif[0x0110] = "SecretCameraModel"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92, exif=exif.tobytes())
    return buf.getvalue()


def _make_frame_data_url(width: int = 1080, height: int = 1920) -> str:
    img = Image.new("RGB", (width, height), color=(250, 246, 238))
    draw = ImageDraw.Draw(img)
    draw.rectangle([135, 355, width - 135, 1425], outline=(154, 52, 18), width=4)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _ffprobe_info(mp4_path: Path) -> dict:
    ffprobe = str(Path(FFMPEG_PATH).with_name("ffprobe.exe")) if FFMPEG_PATH else "ffprobe"
    if not Path(ffprobe).is_file():
        ffprobe = "ffprobe"
    proc = subprocess.run(
        [
            ffprobe,
            "-v", "error",
            "-show_entries", "stream=codec_type,codec_name,width,height:format=duration",
            "-of", "json",
            str(mp4_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class TestGrowthEngineCaptionsAndScripts(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app_main.app)
        self.created_profiles = []
        self.env_patcher = patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
                "SESSION_SECRET": "test_growth_session_secret_0123456789",
                "TOKEN_ENCRYPTION_KEY": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
                "OWNER_ALLOWED_IG_USERNAMES": "mehfilowner",
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                "WHATSAPP_GATEWAY_URL": "https://gate.whapi.cloud",
                "WHATSAPP_GATEWAY_TOKEN": "test_whapi_token_secret_value_999",
                "WHATSAPP_CHANNEL_JID": "120363411180493636@newsletter",
                "META_UNIFIED_CONFIG_ID": "1508098118078123",
            },
            clear=False,
        )
        self.env_patcher.start()

    def tearDown(self):
        for pid in self.created_profiles:
            try:
                delete_creator_by_profile_id(pid)
            except Exception:
                pass
        self.env_patcher.stop()

    def _create_user(self, ig_user_id: str, username: str, with_fb: bool = False):
        prof = upsert_instagram_creator(
            ig_user_id=ig_user_id,
            ig_username=username,
            full_name=username.title(),
            access_token=f"ig_tok_{username}",
        )
        pid = prof["id"]
        self.created_profiles.append(pid)
        if with_fb:
            update_creator_facebook_page(
                pid,
                page_id="fb_page_12345",
                page_name="Mehfil Voice Studio Page",
                page_access_token="fb_secret_page_token_xyz",
            )
        jwt_tok = create_session_token(profile_id=pid, ig_user_id=ig_user_id, ig_username=username)
        return pid, jwt_tok

    def test_01_growth_buckets_challenge_pill_and_link_free_fb(self):
        self.assertEqual(CONTENT_BUCKETS["raat_ke_alfaaz"]["schedule_badge"], "Best after 9:00 PM IST")
        self.assertEqual(CONTENT_BUCKETS["hausla"]["schedule_badge"], "Best 7:00-10:00 AM IST")
        self.assertEqual(format_challenge_pill("@aarav", "Khamoshi"), 'Requested word: "Khamoshi" — @aarav')

        raw_with_url = "रात खामोश है\nऔर याद तुम्हारी है https://mehfilvoicestudio.com/watch www.example.com"
        cleaned_fb = strip_urls_for_facebook_group(raw_with_url)
        self.assertNotIn("https://", cleaned_fb)
        self.assertNotIn("www.example.com", cleaned_fb)
        self.assertNotIn("mehfilvoicestudio.com", cleaned_fb)
        self.assertIn("रात खामोश है", cleaned_fb)

        pack = build_growth_caption_pack(
            script_text="ख़ामोशी बोल उठी\nवक़्त ठहर गया",
            bucket="follower_challenge",
            follower_handle="@aarav",
            challenge_word="Khamoshi",
            growth_cta="Drop YOUR word below!",
            include_whatsapp_funnel=True,
        )
        self.assertIn('Requested word: "Khamoshi" — @aarav', pack["instagram_caption"])
        self.assertIn(WHATSAPP_CHANNEL_FUNNEL_LINE, pack["instagram_caption"])
        self.assertNotRegex(pack["facebook_group_caption"], r"https?://|www\.")
        self.assertIn("— Mehfil Voice Studio", pack["whatsapp_status_text"])

    def test_02_caption_endpoint_and_saved_scripts_crud(self):
        cap_resp = self.client.post(
            "/api/content/generate-caption",
            json={
                "script": "वक़्त के साथ ख़ामोशी बढ़ जाती है\nरात भर याद कोई सताती है",
                "bucket": "follower_challenge",
                "follower_handle": "@aarav",
                "challenge_word": "Khamoshi",
                "growth_cta": "Save this for 2 AM thoughts.",
                "include_whatsapp_funnel": True,
            },
        )
        self.assertEqual(cap_resp.status_code, 200, cap_resp.text)
        cap_data = cap_resp.json()
        self.assertEqual(cap_data["bucket"], "follower_challenge")
        self.assertIn('Requested word: "Khamoshi" — @aarav', cap_data["full_caption"])
        self.assertIn(WHATSAPP_CHANNEL_FUNNEL_LINE, cap_data["full_caption"])
        self.assertNotRegex(cap_data["facebook_group_caption"], r"https?://|www\.")

        pid, jwt_tok = self._create_user("ig_user_scripts_1", "mehfilowner")
        cookies = {"mehfil_session": jwt_tok}

        save_r = self.client.post(
            "/api/scripts",
            cookies=cookies,
            json={
                "title": "Raat Shayari",
                "script_text": "चाँद भी सो गया शहर के शोर में",
                "bucket": "raat_ke_alfaaz",
                "follower_handle": "@aarav",
                "challenge_word": "Khamoshi",
                "audio_url": "/static/output/sample.mp3",
            },
        )
        self.assertEqual(save_r.status_code, 200, save_r.text)
        self.assertIn("no-store", save_r.headers.get("cache-control", "").lower())
        script_id = save_r.json()["script"]["id"]

        list_r = self.client.get("/api/scripts?bucket=raat_ke_alfaaz", cookies=cookies)
        self.assertEqual(list_r.status_code, 200)
        ids = [s["id"] for s in list_r.json()["scripts"]]
        self.assertIn(script_id, ids)

        del_r = self.client.delete(f"/api/scripts/{script_id}", cookies=cookies)
        self.assertEqual(del_r.status_code, 200)
        self.assertTrue(del_r.json()["deleted"])


class TestGrowthMediaPipelines(unittest.TestCase):
    def setUp(self):
        self.temp_paths: list[Path] = []
        self.owner_id = f"test_media_owner_{uuid.uuid4().hex[:8]}"

    def tearDown(self):
        for p in self.temp_paths:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

    def _register_temp_wav(self, seg: AudioSegment, stem: str) -> str:
        fname = f"test_{stem}_{uuid.uuid4().hex[:8]}.wav"
        fpath = OUTPUT_STATIC_DIR / fname
        OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
        seg.export(str(fpath), format="wav")
        self.temp_paths.append(fpath)
        return f"/static/output/{fname}"

    def test_01_card_aspect_ratios_and_exif_strip(self):
        raw_exif_jpg = _make_jpeg_bytes_with_exif(900, 900)
        for ratio, expected in (("9:16", (1080, 1920)), ("4:5", (1080, 1350)), ("1:1", (1080, 1080)), ("16:9", (1920, 1080))):
            out_bytes, w, h = prepare_branded_card_image(raw_exif_jpg, aspect_ratio=ratio, output_format="JPEG", apply_watermark=True)
            self.assertEqual((w, h), expected)
            with Image.open(io.BytesIO(out_bytes)) as img:
                self.assertEqual(img.size, expected)
                self.assertIsNone(img.info.get("exif"))
                self.assertEqual(img.getexif().get(0x010F), None)

    def test_02_seamless_loop_reel_and_cover_dimensions(self):
        padded = (
            AudioSegment.silent(duration=320)
            + Sine(440).to_audio_segment(duration=750).apply_gain(-10)
            + AudioSegment.silent(duration=420)
        )
        audio_url = self._register_temp_wav(padded, "loop")
        frame_url = _make_frame_data_url(1080, 1920)

        loop_res = export_reel_mp4(
            frame_data_url=frame_url,
            audio_url=audio_url,
            include_waveform=True,
            seamless_loop=True,
            owner_user_id=self.owner_id,
        )
        reel_name = Path(loop_res["reel_url"].split("?")[0]).name
        cover_name = Path(loop_res["cover_local_url"].split("?")[0]).name
        reel_path = OUTPUT_STATIC_DIR / reel_name
        cover_path = OUTPUT_STATIC_DIR / cover_name
        self.temp_paths.extend([reel_path, cover_path])

        self.assertTrue(reel_path.is_file())
        self.assertTrue(cover_path.is_file())
        self.assertLess(loop_res["duration_sec"], 1.30)

        probe = _ffprobe_info(reel_path)
        v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
        self.assertEqual((v_stream["width"], v_stream["height"]), (1080, 1920))

    def test_03_horizontal_16x9_compilation_and_chapters(self):
        t1 = self._register_temp_wav(Sine(392).to_audio_segment(duration=700).apply_gain(-12), "comp1")
        t2 = self._register_temp_wav(Sine(494).to_audio_segment(duration=700).apply_gain(-12), "comp2")

        res = export_compilation_mp4(
            tracks=[
                {"title": "Raat Ke Alfaaz I", "script_text": "ख़ामोशी में छुपी थी सदा", "audio_url": t1, "bucket": "raat_ke_alfaaz"},
                {"title": "Hausla II", "script_text": "हौसले से रोशन हुआ सवेरा", "audio_url": t2, "bucket": "hausla"},
            ],
            compilation_title="Late Night Mehfil Mix",
            bg_preset="rain_parchment",
            soundscape_id="none",
            pause_ms=2600,
            owner_user_id=self.owner_id,
        )
        comp_name = Path(res["compilation_url"].split("?")[0]).name
        cover_name = Path(res["cover_url"].split("?")[0]).name
        comp_path = OUTPUT_STATIC_DIR / comp_name
        cover_path = OUTPUT_STATIC_DIR / cover_name
        self.temp_paths.extend([comp_path, cover_path])

        self.assertTrue(comp_path.is_file())
        self.assertEqual(res["track_count"], 2)
        self.assertEqual(res["chapters"][0]["start_sec"], 0.0)
        self.assertGreaterEqual(res["chapters"][1]["start_sec"], 3.0)
        self.assertIn("00:00 Raat Ke Alfaaz I", res["chapters_text"])
        self.assertIn("Hausla II", res["chapters_text"])
        self.assertEqual(
            format_youtube_chapters([{"start_sec": 0, "title": "A"}, {"start_sec": 3.2, "title": "Raat"}]),
            "00:00 A\n00:03 Raat",
        )

        probe = _ffprobe_info(comp_path)
        v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
        a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
        self.assertEqual((v_stream["width"], v_stream["height"]), (1920, 1080))
        self.assertEqual(v_stream["codec_name"], "h264")
        self.assertEqual(a_stream["codec_name"], "aac")


class TestGrowthPublishingAndSecurity(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app_main.app)
        self.created_profiles = []
        self.env_patcher = patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
                "SESSION_SECRET": "test_growth_pub_secret_0123456789",
                "TOKEN_ENCRYPTION_KEY": "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210",
                "OWNER_ALLOWED_IG_USERNAMES": "mehfilowner",
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                "WHATSAPP_GATEWAY_URL": "https://gate.whapi.cloud",
                "WHATSAPP_GATEWAY_TOKEN": "whapi_top_secret_token_do_not_leak",
                "WHATSAPP_CHANNEL_JID": "120363411180493636@newsletter",
                "META_UNIFIED_CONFIG_ID": "1508098118078123",
            },
            clear=False,
        )
        self.env_patcher.start()

    def tearDown(self):
        for pid in self.created_profiles:
            try:
                delete_creator_by_profile_id(pid)
            except Exception:
                pass
        self.env_patcher.stop()

    def _create_user(self, ig_user_id: str, username: str, with_fb: bool = True):
        prof = upsert_instagram_creator(
            ig_user_id=ig_user_id,
            ig_username=username,
            full_name=username,
            access_token=f"ig_secret_tok_{username}",
        )
        pid = prof["id"]
        self.created_profiles.append(pid)
        if with_fb:
            update_creator_facebook_page(
                pid,
                page_id="fb_page_9988",
                page_name="Mehfil Shayari Official",
                page_access_token="fb_page_secret_token_never_expose",
            )
        tok = create_session_token(profile_id=pid, ig_user_id=ig_user_id, ig_username=username)
        return pid, tok

    def test_01_instagram_carousel_publish_and_idor_block(self):
        owner_pid, owner_tok = self._create_user("ig_owner_c1", "mehfilowner")
        _, intruder_tok = self._create_user("ig_other_c2", "randomuser")

        owner_slide1 = f"https://media.mehfilvoicestudio.com/{build_user_r2_key(owner_pid, ext='jpg', filename='s1.jpg')}"
        owner_slide2 = f"https://media.mehfilvoicestudio.com/{build_user_r2_key(owner_pid, ext='jpg', filename='s2.jpg')}"

        # Cross-user IDOR attempt blocked with 403
        idor_resp = self.client.post(
            "/api/instagram/publish",
            cookies={"mehfil_session": intruder_tok},
            json={
                "media_type": "CAROUSEL",
                "carousel_urls": [owner_slide1, owner_slide2],
                "caption": "Trying foreign R2 slide",
            },
        )
        self.assertEqual(idor_resp.status_code, 403)
        self.assertIn("no-store", idor_resp.headers.get("cache-control", "").lower())

        # Valid 2-slide Carousel container sequence
        post_calls = []

        def fake_post(url, **kwargs):
            post_calls.append((url, kwargs.get("data")))
            r = MagicMock()
            r.status_code = 200
            if url.endswith("/media_publish"):
                r.json.return_value = {"id": "ig_published_carousel_777"}
            else:
                r.json.return_value = {"id": f"container_{len(post_calls)}"}
            r.content = b"{}"
            return r

        def fake_get(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.content = b"{}"
            r.json.return_value = {"status_code": "FINISHED", "permalink": "https://www.instagram.com/p/CAROUSEL/"}
            return r

        with patch("backend.services.instagram_service.requests.post", side_effect=fake_post), \
             patch("backend.services.instagram_service.requests.get", side_effect=fake_get):
            res = self.client.post(
                "/api/instagram/publish",
                cookies={"mehfil_session": owner_tok},
                json={
                    "media_type": "CAROUSEL",
                    "carousel_urls": [owner_slide1, owner_slide2],
                    "caption": "2-Slide Shayari",
                    "hashtags": "#HindiShayari",
                    "bucket": "raat_ke_alfaaz",
                },
            )
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["media_type"], "CAROUSEL")
        # 2 child containers + 1 parent CAROUSEL container + 1 media_publish = 4 POST calls
        self.assertEqual(len(post_calls), 4)
        self.assertEqual(post_calls[0][1]["is_carousel_item"], "true")
        self.assertEqual(post_calls[2][1]["media_type"], "CAROUSEL")
        self.assertEqual(post_calls[2][1]["children"], "container_1,container_2")

    def test_02_youtube_shorts_vs_long_form_chapters(self):
        owner_pid, _ = self._create_user("ig_owner_yt", "mehfilowner")
        owner_mp4 = f"https://media.mehfilvoicestudio.com/{build_user_r2_key(owner_pid, ext='mp4', filename='comp.mp4')}"

        conn = {
            "channelId": "UC_TEST_123",
            "channelTitle": "Mehfil Test",
            "access_token": "yt_access_ok",
            "refresh_token": "yt_refresh_ok",
            "expires_at": "2099-01-01T00:00:00+00:00",
        }

        captured_snippets = []

        def fake_yt_get(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.content = b"FAKE_MP4_BYTES"
            return r

        def fake_yt_post(url, **kwargs):
            captured_snippets.append(kwargs.get("json"))
            r = MagicMock()
            r.status_code = 200
            r.headers = {"Location": "https://upload.youtube.example/session/1"}
            r.content = b"{}"
            r.json.return_value = {}
            return r

        def fake_yt_put(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.content = b'{"id":"YT_VID_999"}'
            r.json.return_value = {"id": "YT_VID_999"}
            return r

        with patch("backend.services.youtube_service.requests.get", side_effect=fake_yt_get), \
             patch("backend.services.youtube_service.requests.post", side_effect=fake_yt_post), \
             patch("backend.services.youtube_service.requests.put", side_effect=fake_yt_put):
            res_long = publish_youtube_short(
                connection=conn,
                video_url=owner_mp4,
                title="Midnight Shayari #Shorts",
                description="Soothing compilation.",
                video_format="long_form",
                chapters=[{"start_sec": 0, "title": "Raat I"}, {"start_sec": 95, "title": "Hausla II"}],
                owner_user_id=owner_pid,
            )

        self.assertEqual(res_long["watchUrl"], "https://www.youtube.com/watch?v=YT_VID_999")
        meta = captured_snippets[0]
        self.assertNotIn("#Shorts", meta["snippet"]["title"])
        self.assertNotIn("#Shorts", meta["snippet"]["description"])
        self.assertIn("00:00 Raat I", meta["snippet"]["description"])
        self.assertIn("01:35 Hausla II", meta["snippet"]["description"])

    def test_03_whatsapp_growth_formats_429_retry_and_owner_gate(self):
        owner_pid, owner_tok = self._create_user("ig_owner_wa", "mehfilowner")
        _, other_tok = self._create_user("ig_nonowner_wa", "visitor")
        owner_img = f"https://media.mehfilvoicestudio.com/{build_user_r2_key(owner_pid, ext='jpg', filename='st.jpg')}"

        # Non-owner blocked with 403
        unauth = self.client.post(
            "/api/whatsapp/publish",
            cookies={"mehfil_session": other_tok},
            json={"broadcast_format": "status_image_text", "imageUrl": owner_img},
        )
        self.assertEqual(unauth.status_code, 403)
        self.assertIn("no-store", unauth.headers.get("cache-control", "").lower())

        calls = []

        def fake_wa_post(url, **kwargs):
            calls.append((url, kwargs.get("json")))
            r = MagicMock()
            if len(calls) == 1:
                r.status_code = 429
                r.headers = {"Retry-After": "0"}
                r.content = b"{}"
                r.json.return_value = {}
                return r
            r.status_code = 200
            r.content = b"{}"
            r.json.return_value = {"sent_message": {"id": f"wa_msg_{len(calls)}"}}
            return r

        with patch("backend.services.whatsapp_service.requests.post", side_effect=fake_wa_post), \
             patch("backend.services.whatsapp_service.time.sleep"):
            res = self.client.post(
                "/api/whatsapp/publish",
                cookies={"mehfil_session": owner_tok},
                json={
                    "broadcast_format": "status_image_text",
                    "imageUrl": owner_img,
                    "caption": "Night Verse",
                    "statusText": "चाँद भी थम गया तेरी याद में",
                },
            )
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["broadcastFormat"], "status_image_text")
        self.assertEqual(len(calls), 3)  # 429 retry + /messages/image + /messages/text
        self.assertTrue(calls[1][0].endswith("/messages/image"))
        self.assertTrue(calls[2][0].endswith("/messages/text"))
        self.assertIn("— Mehfil Voice Studio", calls[2][1]["body"])

    def test_04_facebook_owner_only_csrf_and_token_isolation(self):
        owner_pid, owner_tok = self._create_user("ig_owner_fb", "mehfilowner", with_fb=True)
        _, other_tok = self._create_user("ig_other_fb", "visitor", with_fb=False)
        owner_sq = f"https://media.mehfilvoicestudio.com/{build_user_r2_key(owner_pid, ext='jpg', filename='sq.jpg')}"

        # Non-owner blocked with 403 on status and publish
        self.assertEqual(self.client.get("/api/facebook/status", cookies={"mehfil_session": other_tok}).status_code, 403)
        self.assertEqual(
            self.client.post(
                "/api/facebook/publish",
                cookies={"mehfil_session": other_tok},
                json={"media_type": "PHOTO", "media_url": owner_sq},
            ).status_code,
            403,
        )

        # Cross-origin CSRF blocked with 403
        csrf_res = self.client.post(
            "/api/facebook/publish",
            cookies={"mehfil_session": owner_tok},
            headers={"Origin": "https://evil.example.com"},
            json={"media_type": "PHOTO", "media_url": owner_sq},
        )
        self.assertEqual(csrf_res.status_code, 403)

        # Status does NOT expose fb_page_secret_token_never_expose
        st_res = self.client.get("/api/facebook/status", cookies={"mehfil_session": owner_tok})
        self.assertEqual(st_res.status_code, 200)
        self.assertIn("no-store", st_res.headers.get("cache-control", "").lower())
        self.assertNotIn("fb_page_secret_token_never_expose", st_res.text)
        self.assertTrue(st_res.json()["connected"])

        # Compilation route owner gate check
        comp_unauth = self.client.post(
            "/api/compilations/export",
            cookies={"mehfil_session": other_tok},
            json={"tracks": [{"title": "x", "audio_url": "/static/output/x.mp3"}]},
        )
        self.assertEqual(comp_unauth.status_code, 403)

        # Owner FB Page Photo publish
        def fake_fb_post(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.content = b'{"post_id":"fb_page_9988_1122"}'
            r.json.return_value = {"post_id": "fb_page_9988_1122"}
            return r

        with patch("backend.services.facebook_service.requests.post", side_effect=fake_fb_post):
            pub_res = self.client.post(
                "/api/facebook/publish",
                cookies={"mehfil_session": owner_tok},
                json={"media_type": "PHOTO", "media_url": owner_sq, "caption": "Square card"},
            )
        self.assertEqual(pub_res.status_code, 200, pub_res.text)
        self.assertEqual(pub_res.json()["postId"], "fb_page_9988_1122")

    def test_05_client_bundle_zero_secret_leaks_and_sw_routes(self):
        sw_text = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")
        for required_route in ("/api/facebook/", "/api/compilations/", "/api/scripts", "/api/growth/"):
            self.assertIn(required_route, sw_text)
        self.assertIn('app.js?v=16.3', sw_text)
        self.assertIn('saas_studio.js?v=2.8', sw_text)

        forbidden_markers = (
            "WHATSAPP_GATEWAY_TOKEN",
            "META_APP_SECRET",
            "GOOGLE_CLIENT_SECRET",
            "SUPABASE_SERVICE_ROLE_KEY",
            "TOKEN_ENCRYPTION_KEY",
            "yw1Lso",
            "GOCSPX-",
            "4147aa899c",
        )
        client_files = list(STATIC_DIR.glob("*.js")) + [STATIC_DIR / "index.html"]
        for cf in client_files:
            content = cf.read_text(encoding="utf-8")
            for marker in forbidden_markers:
                self.assertNotIn(marker, content, f"Secret marker {marker} found in client asset {cf.name}")


if __name__ == "__main__":
    unittest.main()
