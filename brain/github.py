"""Read and write the vault through GitHub's API."""
import base64
import io
import json
import tarfile
import urllib.error
import urllib.parse
import urllib.request


class Conflict(Exception):
    """The branch moved since the snapshot was taken; reload and try again."""


class Vault:
    def __init__(self, repo, token, branch="main"):
        self.repo, self.token, self.branch = repo, token, branch

    def load(self):
        """Take a snapshot of the latest commit."""
        commit = self._call("GET", f"git/ref/heads/{self.branch}")["object"]["sha"]
        tree = self._call("GET", f"git/trees/{commit}?recursive=1")
        if tree["truncated"]:
            raise RuntimeError("the vault is too large to list")
        return Snapshot(self, commit, {f["path"]: f["sha"] for f in tree["tree"] if f["type"] == "blob"})

    def _call(self, method, path, body=None):
        request = urllib.request.Request(
            f"https://api.github.com/repos/{self.repo}/{path}",
            json.dumps(body).encode() if body is not None else None,
            {
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "notes-bot",
            },
            method=method,
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)


class Snapshot:
    def __init__(self, vault, commit, files):
        self.vault, self.sha, self.files = vault, commit, files

    @property
    def paths(self):
        return list(self.files)

    def read(self, path):
        blob = self.vault._call("GET", f"git/blobs/{self.files[path]}")
        return base64.b64decode(blob["content"]).decode()

    def read_all(self):
        """Return {path: text} for every Markdown file, in a single download."""
        request = urllib.request.Request(
            f"https://api.github.com/repos/{self.vault.repo}/tarball/{self.sha}", headers={"User-Agent": "notes-bot"}
        )
        # GitHub redirects to another host, which must not be sent the token.
        request.add_unredirected_header("Authorization", f"Bearer {self.vault.token}")
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
        notes = {}
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for member in tar:
                path = member.name.partition("/")[2]  # drop the archive's top folder
                if member.isfile() and path.endswith(".md"):
                    notes[path] = tar.extractfile(member).read().decode(errors="replace")
        return notes

    def commit(self, files, message):
        """Write {path: text} as one commit on top of this snapshot. A text of None deletes the file."""
        call = self.vault._call
        entries = [
            {"path": p, "mode": "100644", "type": "blob", **({"sha": None} if t is None else {"content": t})}
            for p, t in files.items()
        ]
        tree = call("POST", "git/trees", {"base_tree": self.sha, "tree": entries})["sha"]
        new = call("POST", "git/commits", {"message": message, "tree": tree, "parents": [self.sha]})["sha"]
        try:
            call("PATCH", f"git/refs/heads/{self.vault.branch}", {"sha": new, "force": False})
        except urllib.error.HTTPError as e:
            if e.code in (409, 422):
                raise Conflict from e
            raise
