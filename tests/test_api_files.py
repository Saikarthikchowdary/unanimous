"""Files through the API: confined to workspaces, stale writes refused, no hints about outside."""

import pytest

V2 = "/api/v2"


@pytest.fixture
def files_api(api):
    root = api.root / "files"
    (api.workspace / "drafts").mkdir()
    (api.workspace / "drafts" / "report FINAL FINAL.md").write_text("v1", encoding="utf-8")
    (api.workspace / ".hidden-settings").write_text("api_key=abc12345", encoding="utf-8")
    (root / "accountant").mkdir()
    (root / "accountant" / "tax.csv").write_text("secret", encoding="utf-8")
    (root / "workspace-old").mkdir()
    (root / "workspace-old" / "old-contacts.csv").write_text("names", encoding="utf-8")
    return api


def content(api, path):
    return api.client.get(f"{V2}/files/work/content", params={"path": path})


def test_list_and_read_inside(files_api):
    workspaces = files_api.client.get(f"{V2}/files").json()
    assert [(w["name"], w["available"]) for w in workspaces] == [("work", True)]
    assert workspaces[0]["path"].endswith("workspace")          # UI M3: the Files screen shows the folder
    listing = files_api.client.get(f"{V2}/files/work").json()
    assert [e["name"] for e in listing] == ["drafts"]                      # the hidden file is not shown
    read = content(files_api, "drafts/report FINAL FINAL.md")
    assert read.json()["content"] == "v1" and read.headers["etag"] == read.json()["etag"]


def test_outside_hidden_and_missing_all_look_the_same(files_api):
    """'Was I ever allowed to know it exists?' - the answers must not differ."""
    def shape(response):
        error = response.json()["error"]
        return response.status_code, error["code"], error["message"].split(" not found")[1]

    answers = {shape(content(files_api, p)) for p in (
        ".hidden-settings", "missing.txt", "drafts/missing.md", "accountant/tax.csv", "workspace-old/old-contacts.csv")}
    assert answers == {(404, "not_found", " in workspace 'work'")}


def test_paths_copied_from_somewhere_else_are_refused(files_api):
    outside = str(files_api.root / "files" / "accountant" / "tax.csv")
    for path in ("../accountant/tax.csv", "../workspace-old/old-contacts.csv", outside):
        response = content(files_api, path)
        assert response.status_code == 422 and "secret" not in response.text


def test_write_create_then_replace_with_etag(files_api):
    put = files_api.client.put
    created = put(f"{V2}/files/work/content", params={"path": "notes/new.md"}, json={"content": "hello"})
    assert created.status_code == 200
    stale_etag = created.json()["etag"]
    assert put(f"{V2}/files/work/content", params={"path": "notes/new.md"}, json={"content": "x"}).status_code == 428
    ok = put(f"{V2}/files/work/content", params={"path": "notes/new.md"}, json={"content": "hello 2"},
             headers={"If-Match": stale_etag})
    assert ok.status_code == 200
    stale = put(f"{V2}/files/work/content", params={"path": "notes/new.md"}, json={"content": "old tab"},
                headers={"If-Match": stale_etag})
    assert stale.status_code == 412
    only_new = put(f"{V2}/files/work/content", params={"path": "notes/new.md"}, json={"content": "y"},
                   headers={"If-None-Match": "*"})
    assert only_new.status_code == 412
    assert content(files_api, "notes/new.md").json()["content"] == "hello 2"
    assert not [p for p in (files_api.workspace / "notes").iterdir() if p.name.endswith(".part")]


def test_writes_outside_or_hidden_are_refused(files_api):
    put = files_api.client.put
    assert put(f"{V2}/files/work/content", params={"path": "../accountant/x.csv"}, json={"content": "x"}).status_code == 422
    assert put(f"{V2}/files/work/content", params={"path": ".bashrc"}, json={"content": "x"}).status_code == 404
    assert not (files_api.root / "files" / "accountant" / "x.csv").exists()


def test_binary_files_are_not_read_as_text(files_api):
    (files_api.workspace / "receipt.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff\xfe")
    response = content(files_api, "receipt.png")
    assert response.status_code == 422 and "not a UTF-8 text file" in response.json()["error"]["message"]
