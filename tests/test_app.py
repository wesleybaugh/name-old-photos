"""Quick checks of the parts that don't need a browser:  python -m pytest tests"""
import json, sys, textwrap
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app


def test_norm_year():
    assert app.norm_year("about 1975") == "1975"
    assert app.norm_year("the 70s") == "1970s"
    assert app.norm_year("1970s") == "1970s"
    assert app.norm_year("1975-76") == "1975-1976"
    assert app.norm_year("1975 to 1977") == "1975-1977"
    assert app.norm_year("no idea") == ""


def test_clean_people():
    assert app.clean_people(["Ann Hale", "ann hale", " unknown ", "", "Joe  Hale,"]) == ["Ann Hale", "Joe Hale"]


def make(tmp_path):
    (tmp_path / "photos" / "Grandma album 3").mkdir(parents=True)
    (tmp_path / "photos" / "Grandma album 3" / "a.jpg").write_bytes(b"x")
    (tmp_path / "photos" / "20240101_001").mkdir()
    (tmp_path / "photos" / "20240101_001" / "b.jpg").write_bytes(b"x")
    (tmp_path / "config.toml").write_text(textwrap.dedent('''
        [[family]]
        name = "Sam Hale"
        born = 1992
        also = ["Sammy"]
        [[family]]
        name = "Joe Hale"
        born = 1938
        died = 2011
        [[people]]
        name = "Ruth"
        passcode = "1"
        chips = [{ label = "Sam", says = "my grandson Sam", person = "Sam Hale" }, "Holiday"]
    '''))
    cfg = app.Config(tmp_path / "config.toml")
    return cfg, app.Library(cfg)


def test_library_and_problems(tmp_path):
    cfg, lib = make(tmp_path)
    assert sorted(lib.files()) == ["20240101_001/b.jpg", "Grandma album 3/a.jpg"]
    assert lib.folder_note("Grandma album 3/a.jpg") == "Grandma album 3"
    assert lib.folder_note("20240101_001/b.jpg") == ""          # scanner-number folders are not notes
    assert lib.problems({"people": ["Sammy"], "year": "1975"})  # before he was born
    assert lib.problems({"people": ["Joe Hale"], "year": "2015"})  # after he died
    assert not lib.problems({"people": ["Sam Hale"], "year": "1990s"})  # a decade that includes 1992 is fine
    assert not lib.problems({"people": ["Someone Else"], "year": "1900"})
    lib.set_label("x.jpg", {"people": ["A"]})
    assert json.loads((tmp_path / "data" / "labels.json").read_text())["x.jpg"]["people"] == ["A"]
    assert lib.turn("x.jpg") == 90 and lib.turn("x.jpg") == 180


def test_family_sheet(tmp_path):
    cfg, lib = make(tmp_path)
    sheet = app.family_sheet(cfg, cfg.people["ruth"])
    assert "Sam Hale; born 1992; also called Sammy" in sheet
    assert "'my grandson Sam' means Sam Hale" in sheet
