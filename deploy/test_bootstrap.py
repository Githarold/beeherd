"""python3 deploy/test_bootstrap.py : first-boot setup used by the container entrypoint."""
import contextlib, io, os, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
os.environ["BEEHERD_APP"] = str(ROOT)
sys.path.insert(0, str(ROOT / "deploy"))
import bootstrap, beeherd

TOKEN = "T" * 40


def run(home, **env):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        bootstrap.main({"BEEHERD_HOME": home, **env})
    return out.getvalue()


class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()

    def who(self, tok):
        return beeherd.Hive(self.home).who(tok)

    def test_generated_token_printed_once_and_works(self):
        out = run(self.home, BEEHERD_OWNER="alice")
        tok = next(l for l in out.splitlines() if l.startswith("bh_"))
        self.assertEqual(self.who(tok), "alice")
        self.assertNotIn("bh_", run(self.home, BEEHERD_OWNER="alice"))  # second boot prints nothing
        self.assertNotIn(tok, (Path(self.home) / "state.json").read_text())  # hash only

    def test_supplied_token_is_never_printed_and_can_be_replaced(self):
        self.assertNotIn(TOKEN, run(self.home, BEEHERD_OWNER="alice", BEEHERD_OWNER_TOKEN=TOKEN))
        self.assertEqual(self.who(TOKEN), "alice")
        run(self.home, BEEHERD_OWNER_TOKEN="N" * 40)
        self.assertEqual((self.who("N" * 40), self.who(TOKEN)), ("alice", None))

    def test_platform_address_is_pinned(self):
        run(self.home, BEEHERD_OWNER="alice", FLY_APP_NAME="myhive")
        self.assertEqual(beeherd.Hive(self.home).state()["public_url"], "https://myhive.fly.dev")
        run(self.home, RENDER_EXTERNAL_URL="https://x.onrender.com", BEEHERD_PUBLIC_URL="https://hive.example")
        self.assertEqual(beeherd.Hive(self.home).state()["public_url"], "https://hive.example")  # an explicit one wins

    def test_refusals(self):
        with self.assertRaises(SystemExit):
            run(self.home, BEEHERD_OWNER="alice", BEEHERD_OWNER_TOKEN="short")
        with self.assertRaises(SystemExit):
            run(self.home, BEEHERD_OWNER="bad name")
        self.assertIn("not created", run(self.home))
        self.assertIsNone(beeherd.Hive(self.home).state())

    def test_boot_invites_capped(self):
        run(self.home, BEEHERD_OWNER="alice", BEEHERD_OWNER_TOKEN=TOKEN)
        self.assertEqual(run(self.home, BEEHERD_BOOT_INVITES="99").count("invite code"), 5)


if __name__ == "__main__":
    unittest.main()
