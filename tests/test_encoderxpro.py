import asyncio
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

# Provide lightweight stubs for third-party packages if running in a minimal test environment
for mod_name in ("dotenv", "aiohttp", "psutil", "pyrogram", "pyrogram.types", "pyrogram.filters"):
    if mod_name not in sys.modules:
        try:
            __import__(mod_name)
        except ImportError:
            stub = types.ModuleType(mod_name)
            if mod_name == "dotenv":
                stub.load_dotenv = lambda *a, **kw: None
            elif mod_name == "aiohttp":
                web_stub = types.ModuleType("aiohttp.web")
                web_stub.Request = object
                web_stub.Response = object
                web_stub.StreamResponse = object
                web_stub.AppRunner = object
                stub.web = web_stub
                sys.modules["aiohttp.web"] = web_stub
            sys.modules[mod_name] = stub

from encoderxpro import auth, config, database, encoding, mediainfo, metadata, storage, utils


class TestEncoderXPro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ex_test_")
        self.db_path = os.path.join(self.tmp, "test.db")
        self.test_db = database.Database(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_owner_only_auth(self):
        with patch.object(auth, "OWNER_ID", 111222333), patch.object(auth, "db", self.test_db):
            self.assertTrue(auth.is_owner(111222333))
            self.assertTrue(auth.is_authorized(111222333))
            self.assertFalse(auth.is_owner(999888777))
            self.assertFalse(auth.is_authorized(999888777))

            self.test_db.add_auth_user(999888777, "auth")
            self.assertTrue(auth.is_authorized(999888777))
            self.assertFalse(auth.is_sudo(999888777))

            self.test_db.add_auth_user(999888777, "sudo")
            self.assertTrue(auth.is_sudo(999888777))

        # Fail-closed when OWNER_ID == 0
        with patch.object(auth, "OWNER_ID", 0):
            self.assertFalse(auth.is_owner(0))
            self.assertFalse(auth.is_owner(111222333))

    def test_ssrf_url_validation(self):
        for bad in (
            "http://127.0.0.1/video.mkv",
            "http://localhost:8080/file.mp4",
            "http://10.0.0.5/internal.mkv",
            "http://192.168.1.10/movie.mkv",
            "http://169.254.169.254/latest/meta-data",
            "file:///etc/passwd",
            "ftp://example.com/a.mkv",
        ):
            ok, _ = utils.validate_ddl_url(bad)
            self.assertFalse(ok, f"Expected SSRF block for {bad}")

        ok_ip, _ = utils.validate_ddl_url("https://8.8.8.8/sample.mkv")
        self.assertTrue(ok_ip)

    def test_database_persistence_and_restart_recovery(self):
        tid = utils.generate_task_id()
        t = self.test_db.create_task(tid, 111222333, "ddl", "movie.mkv", 111222333, 1, input_url="https://example.com/a.mkv")
        self.assertEqual(t["status"], "CONFIGURING")
        self.test_db.update_task(tid, status="ENCODING", stage="Encoding Video", progress=42.5)
        self.assertEqual(self.test_db.get_task(tid)["progress"], 42.5)

        count = self.test_db.mark_interrupted_on_startup()
        self.assertEqual(count, 1)
        self.assertEqual(self.test_db.get_task(tid)["status"], "INTERRUPTED")

    def test_metadata_prefix_suffix_formatting(self):
        self.assertEqual(
            metadata.format_stream_title("English AAC 5.1", prefix="@CINEMINES"),
            "@CINEMINES - English AAC 5.1",
        )
        self.assertEqual(
            metadata.format_stream_title("English", suffix="@CINEMINES"),
            "English - @CINEMINES",
        )
        self.assertEqual(
            metadata.format_stream_title("Hindi", prefix="@A", suffix="@B"),
            "@A - Hindi - @B",
        )

    def test_validation_rules(self):
        cfg = database.default_task_settings()
        cfg["codec"] = "H.265"
        cfg["tune"] = "Film"
        cfg["audio_codec"] = "ALAC"
        cfg["audio_bitrate"] = "320"
        ok, notes = encoding.validate_encoding_settings(cfg)
        self.assertTrue(ok)
        self.assertTrue(any("libx265" in n for n in notes))
        self.assertTrue(any("ALAC" in n for n in notes))

        cfg["crf"] = 99
        ok_bad, _ = encoding.validate_encoding_settings(cfg)
        self.assertFalse(ok_bad)

    def test_real_ffmpeg_encode_probe_and_mediainfo(self):
        async def _run():
            src_mkv = os.path.join(self.tmp, "sample.mkv")
            gen_cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-f", "lavfi", "-i", "sine=frequency=880:duration=1",
                "-map", "0:v", "-map", "1:a", "-map", "2:a",
                "-metadata:s:a:0", "language=eng", "-metadata:s:a:0", "title=English AAC 2.0",
                "-metadata:s:a:1", "language=hin", "-metadata:s:a:1", "title=Hindi AAC 2.0",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                src_mkv,
            ]
            proc = await asyncio.create_subprocess_exec(*gen_cmd)
            await proc.wait()
            self.assertTrue(os.path.exists(src_mkv))

            probe_in = await mediainfo.probe_media(src_mkv)
            mi_text = mediainfo.format_mediainfo_text(probe_in, "sample.mkv")
            self.assertIn("[General]", mi_text)
            self.assertIn("[Video #1]", mi_text)
            self.assertIn("[Audio #1]", mi_text)
            self.assertIn("[Audio #2]", mi_text)

            cfg = database.default_task_settings()
            cfg["ext"] = "MKV"
            cfg["codec"] = "H.264"
            cfg["bits"] = "8"
            cfg["crf"] = 26
            cfg["preset"] = "UltraFast"
            cfg["cabac"] = True
            cfg["reframe"] = "4"
            cfg["meta_title"] = "Sample Encoded"
            cfg["meta_author"] = "ENCODERXPRO"
            cfg["meta_prefix"] = "@CINEMINES"
            cfg["meta_suffix"] = ""

            out_mkv = os.path.join(self.tmp, "encoded.mkv")
            prog_txt = os.path.join(self.tmp, "progress.txt")
            cmd = encoding.build_ffmpeg_command(src_mkv, out_mkv, cfg, probe_in, progress_file=prog_txt)
            await encoding.run_ffmpeg_encode(cmd, prog_txt, 1.0)

            self.assertTrue(os.path.exists(out_mkv))
            probe_out = await mediainfo.probe_media(out_mkv)
            a_streams = [s for s in probe_out["streams"] if s["codec_type"] == "audio"]
            self.assertEqual(len(a_streams), 2)
            self.assertEqual(a_streams[0]["tags"]["title"], "@CINEMINES - English AAC 2.0")
            self.assertEqual(a_streams[1]["tags"]["title"], "@CINEMINES - Hindi AAC 2.0")
            self.assertEqual(a_streams[0]["tags"]["language"], "eng")
            self.assertEqual(a_streams[1]["tags"]["language"], "hin")

        asyncio.run(_run())

    def test_part_splitting_and_sha256_manifest(self):
        big_file = os.path.join(self.tmp, "big.bin")
        payload = os.urandom(250_000)
        with open(big_file, "wb") as f:
            f.write(payload)

        parts_dir = os.path.join(self.tmp, "parts")
        parts, manifest_path, html_path = storage.split_file_into_parts(big_file, parts_dir, part_size=100_000)
        self.assertEqual(len(parts), 3)
        self.assertTrue(os.path.exists(manifest_path))
        self.assertTrue(os.path.exists(html_path))

        with open(manifest_path, "r", encoding="utf-8") as mf:
            manifest = json.load(mf)
        self.assertEqual(manifest["part_count"], 3)

        reassembled = b""
        for p in parts:
            with open(p["path"], "rb") as pf:
                reassembled += pf.read()
        self.assertEqual(reassembled, payload)

    def test_max_workers_cap(self):
        self.assertGreaterEqual(config.MAX_WORKERS, 1)
        self.assertLessEqual(config.MAX_WORKERS, 15)


if __name__ == "__main__":
    unittest.main()
