"""When the nightly run publishes, proves and puts up the site, and when it leaves things alone."""

import subprocess

import pytest

from maston import nightly

RATTLE = "3" * 40


@pytest.fixture
def night(tmp_path):
    """One night: what Verne lists, what the registry holds, and what each step answers."""

    class Night:
        rattle, listed, updated, site = RATTLE, True, 0, 0

        def __init__(self):
            self.held = [{"name": "a/one", "version": "0.1.0", "verdict": "proved", "yanked": None}]
            self.did, self.said, self.proves = [], [], "proved"

        def fetch(self, folder):
            folder.mkdir(exist_ok=True)
            if self.listed:
                (folder / nightly.WORKSPACE).write_text(f'[workspace]\nrattle = "{RATTLE}"\n')
            return "c" * 40

        def new(self, version, verdict="pending"):
            self.held.append({"name": "a/one", "version": version, "verdict": verdict, "yanked": None})

        def step(self, name, answer=0):
            self.did.append(name)
            return answer

        def verify(self, _, which):
            for it in self.held:
                if it["verdict"] == "pending" if which == "--all" else which == f"{it['name']}@{it['version']}":
                    it["verdict"] = self.proves
            return self.step(f"verify {which}")

        def run(self):
            self.did.clear()
            return nightly.run(
                tmp_path, self.rattle, lambda: self.held, lambda _: self.step("rules"), lambda _: self.step("update", self.updated),
                self.verify, lambda: self.step("site", self.site), self.fetch, self.said.append,
            )

    return Night()


def test_the_site_is_made_only_when_something_changed(night):
    assert night.run() == 0 and night.did == ["rules", "update", "site"]
    assert night.run() == 0 and night.did == ["rules", "update"]
    night.new("0.1.1")
    assert night.run() == 0 and night.did == ["rules", "update", "verify --all", "site"]


def test_a_failed_proof_keeps_the_site_as_it_is_every_night(night):
    night.new("0.1.1")
    night.proves = "failed"
    for did in (["rules", "update", "verify --all"], ["rules", "update", "verify a/one@0.1.1"]):
        assert night.run() == 1 and night.did == did and night.said[-1].endswith("a/one 0.1.1 is failed")
    night.new("0.1.2", "conditional")
    assert night.run() == 0 and night.did[-1] == "site"


def test_a_site_that_could_not_be_put_up_is_tried_again(night):
    night.site = 1
    assert night.run() == 1
    night.site = 0
    assert night.run() == 0 and night.did[-1] == "site"


def test_nothing_happens_before_verne_lists_its_packages(night):
    night.listed = False
    assert night.run() == 0 and night.did == []


def test_another_rattle_is_left_to_a_person(night):
    night.rattle = "4" * 40
    assert night.run() == 1 and night.did == [] and "by hand" in night.said[-1]


def test_one_run_at_a_time(night, tmp_path):
    import fcntl

    with open(tmp_path / "nightly.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert night.run() == 1 and night.did == []


def test_the_clone_follows_the_branch(tmp_path):
    source, clone = tmp_path / "source", tmp_path / "clone"

    def git(*words):
        subprocess.run(["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@t.invalid", *words], check=True, capture_output=True)

    source.mkdir()
    git("init", "-b", "main")
    for text in ("one", "two"):
        (source / "file").write_text(text)
        git("add", "file")
        git("commit", "-m", text, "--amend" if text == "two" else "--no-edit")  # a rewritten branch too
        nightly.fetch(clone, str(source), "main")
        assert (clone / "file").read_text() == text


def test_a_failure_that_was_not_the_proofs_is_made_good_the_next_night(night):
    night.new("0.1.1", "failed")
    assert night.run() == 0 and night.did == ["rules", "update", "verify a/one@0.1.1", "site"]


def test_a_yank_reaches_the_site(night):
    night.new("0.1.1", "proved")
    assert night.run() == 0
    night.held[0]["yanked"] = "a mistake"
    assert night.run() == 0 and night.did[-1] == "site"


def test_a_killed_run_leaves_no_lock_behind(tmp_path):
    source, clone = tmp_path / "source", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "-b", "main", str(source)], check=True)
    subprocess.run(["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    nightly.fetch(clone, str(source), "main")
    (clone / ".git/index.lock").touch()
    nightly.fetch(clone, str(source), "main")
    with pytest.raises(ValueError, match="git fetch failed"):
        nightly.fetch(clone, str(source), "no-such-branch")
