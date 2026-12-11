#!/usr/bin/env python3
"""Create, verify, then remove a temporary GitHub draft Release."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_hex

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from release_notes_studio.github_release_publish.core import _credential, create_release


API_URL = "https://api.github.com"


def _request(endpoint: str, credential: str, method: str = "GET") -> dict | None:
    request = urllib.request.Request(
        endpoint,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {credential}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "release-notes-studio-api-smoke",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if method == "DELETE":
                return {"status": response.status}
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise RuntimeError(f"GitHub API {method} failed with HTTP {error.code}.") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError("Could not connect to the GitHub API.") from error
    if not isinstance(result, dict):
        raise RuntimeError("GitHub API returned an unexpected response.")
    return result


def _api_repository(repository: str) -> str:
    owner, name = repository.split("/", 1)
    return f"{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}"


def _verify_release(created: dict, endpoint: str, tag: str, title: str, body: str) -> dict[str, bool]:
    returned_release_url = urllib.parse.urlsplit(str(created.get("url", "")))
    expected_release_path = urllib.parse.urlsplit(endpoint).path
    return {
        "repository_matches": (
            returned_release_url.scheme == "https"
            and returned_release_url.hostname == "api.github.com"
            and returned_release_url.path.rstrip("/").casefold() == expected_release_path.casefold()
        ),
        "tag_matches": created.get("tag_name") == tag,
        "title_matches": created.get("name") == title,
        "body_matches": created.get("body") == body,
        "draft": created.get("draft") is True,
    }


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise RuntimeError("Could not create or remove the temporary local tag.")
    return result.stdout.strip()


def run_smoke(repository: str, repo_path: Path, record_path: Path) -> dict:
    tag = f"release-notes-api-smoke-{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{token_hex(4)}"
    marker = token_hex(8)
    title = f"Release Notes API smoke test {marker}"
    body = f"Temporary API smoke test. Marker: {marker}. This draft should be deleted.\n"
    owner_repo = _api_repository(repository)
    credential: str | None = None
    release_id: int | None = None
    local_tag_created = False
    verification = {
        "repository_matches": False,
        "tag_matches": False,
        "title_matches": False,
        "body_matches": False,
        "draft": False,
    }
    cleanup = {
        "release_deleted": False,
        "release_absent": False,
        "remote_tag_deleted": False,
        "remote_tag_absent": False,
        "local_tag_deleted": False,
        "local_tag_absent": False,
    }
    failure: str | None = None
    commit: str | None = None
    create_attempted = False
    release_verified = False
    release_by_tag_endpoint = f"{API_URL}/repos/{owner_repo}/releases/tags/{urllib.parse.quote(tag, safe='')}"
    tag_endpoint = f"{API_URL}/repos/{owner_repo}/git/refs/tags/{urllib.parse.quote(tag, safe='')}"

    try:
        credential = _credential(None)
        commit = _git(repo_path, "rev-parse", "--verify", "HEAD")
        if _request(release_by_tag_endpoint, credential) is not None:
            raise RuntimeError("The temporary tag already has a Release; no remote object was changed.")
        if _request(tag_endpoint, credential) is not None:
            raise RuntimeError("The temporary tag already exists remotely; no remote object was changed.")
        _git(repo_path, "tag", tag, commit)
        local_tag_created = True
        create_attempted = True
        release = create_release(repo_path, repository, tag, title, body, draft=True, token=credential)
        release_id = int(release["id"])
        release_endpoint = f"{API_URL}/repos/{owner_repo}/releases/{release_id}"
        created = _request(release_endpoint, credential)
        if created is None:
            raise RuntimeError("Created Release could not be read back.")
        verification = _verify_release(created, release_endpoint, tag, title, body)
        if not all(verification.values()):
            raise RuntimeError("Release repository, tag, title, body, or draft status did not match the request.")
        release_verified = True
    except Exception as error:  # record a concise failure while still attempting cleanup
        failure = str(error) or type(error).__name__
    finally:
        # A POST can succeed remotely even when its response is lost. Recover only
        # the Release whose random tag and complete payload identify this run.
        if create_attempted and credential is not None and not release_verified:
            try:
                recovered = _request(release_by_tag_endpoint, credential)
                if recovered is None:
                    if release_id is None:
                        cleanup["release_absent"] = True
                    else:
                        release_endpoint = f"{API_URL}/repos/{owner_repo}/releases/{release_id}"
                        cleanup["release_absent"] = _request(release_endpoint, credential) is None
                else:
                    candidate_id = recovered.get("id")
                    if not isinstance(candidate_id, int) or isinstance(candidate_id, bool):
                        raise RuntimeError("The temporary Release could not be safely identified for cleanup.")
                    candidate_endpoint = f"{API_URL}/repos/{owner_repo}/releases/{candidate_id}"
                    recovered_verification = _verify_release(recovered, candidate_endpoint, tag, title, body)
                    if not all(recovered_verification.values()):
                        raise RuntimeError("A Release using the temporary tag did not match this smoke test; it was left untouched.")
                    release_id = candidate_id
                    verification = recovered_verification
                    release_verified = True
            except Exception as error:
                failure = failure or str(error) or type(error).__name__
        if release_id is not None and credential is not None and release_verified:
            release_endpoint = f"{API_URL}/repos/{owner_repo}/releases/{release_id}"
            try:
                deleted = _request(release_endpoint, credential, "DELETE")
                cleanup["release_deleted"] = deleted == {"status": 204}
                cleanup["release_absent"] = (
                    _request(release_endpoint, credential) is None
                    and _request(release_by_tag_endpoint, credential) is None
                )
            except Exception as error:
                failure = failure or str(error) or type(error).__name__
        elif create_attempted and credential is not None and not cleanup["release_absent"]:
            try:
                release_absent = _request(release_by_tag_endpoint, credential) is None
                if release_absent and release_id is not None:
                    release_endpoint = f"{API_URL}/repos/{owner_repo}/releases/{release_id}"
                    release_absent = _request(release_endpoint, credential) is None
                cleanup["release_absent"] = release_absent
            except Exception as error:
                failure = failure or str(error) or type(error).__name__
        if create_attempted and credential is not None and cleanup["release_absent"]:
            try:
                remote_tag = _request(tag_endpoint, credential)
                if remote_tag is None:
                    cleanup["remote_tag_absent"] = True
                else:
                    remote_tag_sha = remote_tag.get("object", {}).get("sha")
                    if commit is None or remote_tag_sha != commit:
                        raise RuntimeError("The remote temporary tag points to another commit; it was left untouched.")
                    deleted_tag = _request(tag_endpoint, credential, "DELETE")
                    cleanup["remote_tag_deleted"] = deleted_tag == {"status": 204}
                cleanup["remote_tag_absent"] = _request(tag_endpoint, credential) is None
            except Exception as error:
                failure = failure or str(error) or type(error).__name__
        if local_tag_created:
            try:
                _git(repo_path, "tag", "-d", tag)
                cleanup["local_tag_deleted"] = True
                exists = subprocess.run(
                    ["git", "-C", str(repo_path), "show-ref", "--verify", "--quiet", f"refs/tags/{tag}"],
                    check=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                cleanup["local_tag_absent"] = exists.returncode == 1
            except Exception as error:
                failure = failure or str(error) or type(error).__name__

    result = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "repository": repository,
        "tag": tag,
        "release_id": release_id,
        "title": title,
        "body_marker": marker,
        "draft_requested": True,
        "verification": verification,
        "cleanup": cleanup,
        "passed": failure is None and all(verification.values()) and all(cleanup.values()),
    }
    if failure:
        result["error"] = failure

    record_path.parent.mkdir(parents=True, exist_ok=True)
    record_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="Dedicated writable GitHub test repository, owner/name")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Local Git checkout supplying the target commit")
    parser.add_argument(
        "--record",
        type=Path,
        default=Path("github-release-api-smoke-result.json"),
        help="Path for a credential-free JSON validation record",
    )
    args = parser.parse_args()
    if args.repository.count("/") != 1 or any(not part.strip() for part in args.repository.split("/")):
        parser.error("--repository must be owner/name")

    try:
        result = run_smoke(args.repository, args.repo.expanduser().resolve(), args.record.expanduser().resolve())
    except Exception as error:
        print(f"GitHub Release API smoke test could not run: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
