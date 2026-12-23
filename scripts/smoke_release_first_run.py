#!/usr/bin/env python3
"""从源码构建安装产物，验证安装后的首次演示与真实 Git 范围导出。"""

from __future__ import annotations

import hashlib
import json
import importlib.util
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from typing import TextIO
import zipfile


ROOT = Path(__file__).resolve().parents[1]
HISTORY_RESOURCE = "release_notes_studio/first_release/history.json"


class CommandRunner:
    def __init__(self, environment: dict[str, str], log: TextIO) -> None:
        self.environment = environment
        self.log = log

    def run(
        self,
        command: list[str],
        *,
        cwd: Path,
        expected_returncode: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        self.log.write(f"\n工作目录 {cwd}\n$ {shlex.join(command)}\n")
        self.log.flush()
        result = subprocess.run(
            command,
            cwd=cwd,
            env=self.environment,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        for label, output in (("stdout", result.stdout), ("stderr", result.stderr)):
            self.log.write(f"[{label}]\n{output}")
            if output and not output.endswith("\n"):
                self.log.write("\n")
        self.log.write(f"[exit code] {result.returncode}\n")
        self.log.flush()
        if result.returncode != expected_returncode:
            raise RuntimeError(
                f"命令退出码为 {result.returncode}，预期为 {expected_returncode}，请查看完整日志。\n"
                f"工作目录 {cwd}\n命令 {shlex.join(command)}"
            )
        return result

    def git(self, repo: Path, *arguments: str) -> str:
        return self.run(["git", *arguments], cwd=repo).stdout.strip()


def tree_snapshot(
    root: Path,
    *,
    exclude_git_metadata: bool = False,
) -> tuple[tuple[str, str], ...]:
    snapshot = []
    for path in root.rglob("*"):
        relative_path = path.relative_to(root)
        if exclude_git_metadata and relative_path.parts[0] == ".git":
            continue
        if path.is_symlink():
            fingerprint = f"symlink:{os.readlink(path)}"
        elif path.is_file():
            fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            continue
        snapshot.append((relative_path.as_posix(), fingerprint))
    return tuple(sorted(snapshot))


def repository_snapshot(repo: Path, runner: CommandRunner) -> tuple[object, ...]:
    return (
        runner.git(repo, "rev-parse", "HEAD"),
        runner.git(repo, "for-each-ref", "--format=%(refname)%09%(objectname)"),
        runner.git(repo, "status", "--porcelain=v1", "--untracked-files=all"),
        tree_snapshot(repo, exclude_git_metadata=True),
    )


def assert_repository_unchanged(
    repo: Path,
    runner: CommandRunner,
    expected_snapshot: tuple[object, ...],
) -> None:
    if repository_snapshot(repo, runner) != expected_snapshot:
        raise AssertionError("generate 改动了仓库引用、状态或工作树。")


def clean_environment(workspace: Path) -> dict[str, str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_")
        and not key.startswith(("GITHUB_", "GH_"))
        and key not in {
            "PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE", "VIRTUAL_ENV",
            "__PYVENV_LAUNCHER__", "PIP_TARGET", "PIP_PREFIX", "PIP_ROOT", "PIP_USER",
            "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        }
    }
    temporary = workspace / "temporary files"
    temporary.mkdir()
    environment.update(
        {
            "TMPDIR": str(temporary),
            "TMP": str(temporary),
            "TEMP": str(temporary),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "PIP_CONFIG_FILE": os.devnull,
            "PIP_CACHE_DIR": str(workspace / "cache" / "pip"),
            "UV_CACHE_DIR": str(workspace / "cache" / "uv"),
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PIP_NO_INPUT": "1",
            "PIP_PROGRESS_BAR": "off",
            "PIP_NO_COLOR": "1",
            "NO_COLOR": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return environment


def copy_clean_source(destination: Path, runner: CommandRunner) -> None:
    files = runner.run(
        [
            "git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--",
            "pyproject.toml", "README.md", "LICENSE", "release_notes_studio/",
            "examples/first_release/",
        ],
        cwd=ROOT,
    ).stdout.split("\0")
    destination.mkdir()
    for relative_path in files:
        if not relative_path:
            continue
        source = ROOT / relative_path
        if not source.is_file():
            continue
        target = destination / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def verify_artifacts(source: Path, artifacts: Path) -> tuple[Path, dict, list[str]]:
    wheels = list(artifacts.glob("*.whl"))
    sdists = list(artifacts.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise AssertionError("构建结果必须各包含一个 sdist 与 wheel。")

    fixture = json.loads((source / "examples/first_release/history.json").read_text(encoding="utf-8"))
    resources = [
        HISTORY_RESOURCE,
        *sorted(
            path.relative_to(source).as_posix()
            for path in (source / "release_notes_studio/static").glob("*.html")
        ),
    ]
    with zipfile.ZipFile(wheels[0]) as wheel:
        for resource in resources:
            if resource not in wheel.namelist():
                raise AssertionError(f"wheel 缺少运行资源 {resource}")
        if json.loads(wheel.read(HISTORY_RESOURCE)) != fixture:
            raise AssertionError("wheel 内的演示资源与源码示例不同。")

    sdist_resources = {
        HISTORY_RESOURCE: "examples/first_release/history.json",
        **{
            resource: resource
            for resource in resources
            if resource != HISTORY_RESOURCE
        },
    }
    with tarfile.open(sdists[0]) as sdist:
        names = sdist.getnames()
        for resource, archive_path in sdist_resources.items():
            matches = [name for name in names if name.endswith(f"/{archive_path}")]
            if len(matches) != 1:
                raise AssertionError(f"sdist 缺少唯一的运行资源 {resource}")
            if resource == HISTORY_RESOURCE:
                resource_file = sdist.extractfile(matches[0])
                if resource_file is None or json.load(resource_file) != fixture:
                    raise AssertionError("sdist 内的演示资源与源码示例不同。")
    return wheels[0], fixture, resources


def output_path(stdout: str, label: str) -> Path:
    prefix = f"{label}："
    matches = [line[len(prefix):].strip() for line in stdout.splitlines() if line.startswith(prefix)]
    if len(matches) != 1 or not Path(matches[0]).is_absolute():
        raise AssertionError(f"demo 没有返回唯一的绝对路径 {label}")
    return Path(matches[0]).resolve()


def build_command(environment: dict[str, str], artifacts: Path, source: Path) -> list[str]:
    """选择可用的构建入口，避免把构建工具误当成项目运行依赖。"""
    if importlib.util.find_spec("build") is not None:
        return [
            sys.executable,
            "-m",
            "build",
            "--no-isolation",
            "--outdir",
            str(artifacts),
            str(source),
        ]
    uv_executable = shutil.which("uv", path=environment.get("PATH"))
    if uv_executable is None:
        raise RuntimeError(
            "当前 Python 没有 build 模块，且 PATH 中没有 uv，无法构建首次安装演示产物。"
        )
    return [
        uv_executable,
        "build",
        "--out-dir",
        str(artifacts),
        str(source),
    ]


def verify_range(
    runner: CommandRunner,
    *,
    repo: Path,
    output: Path,
    from_ref: str,
    to_ref: str,
    title: str,
    expected_history: list[str],
    expected_range: list[str],
) -> None:
    if Path(runner.git(repo, "rev-parse", "--show-toplevel")).resolve() != repo.resolve():
        raise AssertionError("生成结果没有对应的独立 Git 仓库。")
    history = [
        tuple(line.split("\t", 1))
        for line in runner.git(repo, "log", "--reverse", "--format=%H%x09%s", "HEAD").splitlines()
    ]
    commits = [
        tuple(line.split("\t", 1))
        for line in runner.git(
            repo, "log", "--reverse", "--format=%H%x09%s", f"{from_ref}..{to_ref}"
        ).splitlines()
    ]
    if [subject for _, subject in history] != expected_history:
        raise AssertionError("实际 Git 历史与预期提交不同。")
    if [subject for _, subject in commits] != expected_range:
        raise AssertionError("实际 Git 标签范围与预期提交不同。")

    markdown = output.read_text(encoding="utf-8")
    runner.log.write(f"\n生成的 Markdown {output}\n{markdown}\n")
    runner.log.flush()
    if not markdown.startswith(f"# {title}\n"):
        raise AssertionError("生成的 Markdown 缺少预期标题。")
    for commit_hash, subject in commits:
        if subject not in markdown or f"`{commit_hash[:7]}`" not in markdown:
            raise AssertionError(f"Markdown 缺少范围内提交及其真实哈希 {subject!r}")
    included_hashes = {commit_hash for commit_hash, _ in commits}
    for commit_hash, subject in history:
        if commit_hash not in included_hashes:
            if subject in markdown or f"`{commit_hash[:7]}`" in markdown:
                raise AssertionError(f"Markdown 包含范围外提交 {subject!r}")


def create_second_repository(repo: Path, runner: CommandRunner) -> list[str]:
    repo.mkdir()
    runner.git(repo, "init", "-q")
    runner.git(repo, "config", "user.name", "首次运行冒烟验证")
    runner.git(repo, "config", "user.email", "first-run-smoke@example.invalid")
    runner.git(repo, "config", "commit.gpgsign", "false")
    runner.git(repo, "config", "tag.gpgsign", "false")
    history = [
        ("chore: 第二仓库的起始提交", "README.md", "第二个临时项目\n", "版本-2.0"),
        ("feat: 导出第二个仓库的发布说明", "src/export.py", "EXPORT = True\n", None),
        ("fix: 修复第二个仓库的中文路径", "docs/发布 说明.md", "路径修复\n", "版本-2.1"),
        ("feat: 第二仓库的后续版本", "src/next.py", "NEXT = True\n", None),
    ]
    for subject, filename, content, tag in history:
        destination = repo / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        runner.git(repo, "add", "--", filename)
        runner.git(repo, "commit", "-q", "-m", subject)
        if tag:
            runner.git(repo, "tag", tag)
    return [subject for subject, _, _, _ in history]


def smoke_test(workspace: Path, log: TextIO) -> None:
    environment = clean_environment(workspace)
    runner = CommandRunner(environment, log)
    source = workspace / "clean source"
    outside = workspace / "outside source"
    outside.mkdir()
    copy_clean_source(source, runner)

    artifacts = workspace / "artifacts"
    runner.run(build_command(environment, artifacts, source), cwd=outside)
    wheel, fixture, resources = verify_artifacts(source, artifacts)
    source_snapshot = tree_snapshot(source)

    runtime = workspace / "runtime environment"
    runner.run([sys.executable, "-m", "venv", str(runtime)], cwd=outside)
    python = venv_python(runtime)
    runner.run([str(python), "-m", "pip", "install", str(wheel)], cwd=outside)
    environment = environment.copy()
    environment["VIRTUAL_ENV"] = str(runtime)
    environment["PATH"] = os.pathsep.join((str(python.parent), environment.get("PATH", "")))
    runner = CommandRunner(environment, log)
    executable = shutil.which("release-notes-studio", path=str(python.parent))
    if executable is None:
        raise AssertionError("安装产物没有创建 release-notes-studio 命令入口。")

    probe = runner.run(
        [
            str(python), "-I", "-c",
            "import importlib.resources as resources\n"
            "import json\n"
            "from pathlib import Path\n"
            "import sys\n"
            "import release_notes_studio\n"
            "root = resources.files('release_notes_studio')\n"
            "print(json.dumps({\n"
            "    'package_file': str(Path(release_notes_studio.__file__).resolve()),\n"
            "    'history': json.loads(root.joinpath('first_release/history.json').read_text(encoding='utf-8')),\n"
            "    'resources': {name: root.joinpath(name.removeprefix('release_notes_studio/')).is_file()\n"
            "                  for name in json.loads(sys.argv[1])},\n"
            "}, ensure_ascii=False))\n",
            json.dumps(resources),
        ],
        cwd=outside,
    )
    installed = json.loads(probe.stdout)
    package_file = Path(installed["package_file"]).resolve()
    if not package_file.is_relative_to(runtime.resolve()):
        raise AssertionError("运行环境没有使用刚安装的包。")
    source_package = (ROOT / "release_notes_studio").resolve()
    if package_file.is_relative_to(source.resolve()) or package_file.is_relative_to(source_package):
        raise AssertionError("运行环境仍从源码 snapshot 或当前仓库加载包。")
    if installed["history"] != fixture or not all(installed["resources"].values()):
        raise AssertionError("安装后的运行资源不完整或与源码示例不同。")

    demo = runner.run([executable, "demo"], cwd=outside)
    demo_root = output_path(demo.stdout, "演示目录")
    demo_repo = output_path(demo.stdout, "示例仓库")
    demo_output = output_path(demo.stdout, "Markdown 文件")
    if not demo_root.is_relative_to(Path(environment["TMPDIR"]).resolve()):
        raise AssertionError("demo 没有使用隔离的临时目录。")
    if not demo_repo.is_relative_to(demo_root) or not demo_output.is_relative_to(demo_root):
        raise AssertionError("demo 返回的仓库或 Markdown 文件位于演示目录之外。")
    from_ref, to_ref = fixture["from_ref"], fixture["to_ref"]
    if f"正式入口：{executable}" not in demo.stdout.splitlines():
        raise AssertionError("demo 的预览和导出没有显示安装后的正式入口。")
    if f"版本范围：{from_ref}..{to_ref}" not in demo.stdout.splitlines():
        raise AssertionError("demo 没有打印可复用的 Git 版本范围。")
    expected_next_command = (
        "release-notes-studio generate START_REF TARGET_REF "
        "--repo /path/to/your/repository --output RELEASE.md"
    )
    if expected_next_command not in demo.stdout.splitlines():
        raise AssertionError("demo 没有打印准确的下一步命令。")
    tags = {commit.get("tag"): index for index, commit in enumerate(fixture["commits"])}
    subjects = [commit["subject"] for commit in fixture["commits"]]
    verify_range(
        runner,
        repo=demo_repo,
        output=demo_output,
        from_ref=from_ref,
        to_ref=to_ref,
        title=fixture["title"],
        expected_history=subjects,
        expected_range=subjects[tags[from_ref] + 1:tags[to_ref] + 1],
    )

    second_repo = workspace / "second repository"
    second_history = create_second_repository(second_repo, runner)
    from_ref, to_ref = "版本-2.0", "版本-2.1"
    if runner.git(second_repo, "remote"):
        raise AssertionError("第二仓库应保持无远程配置。")
    second_repo_snapshot = repository_snapshot(second_repo, runner)

    missing_output = outside / "missing refs.md"
    missing_refs = runner.run(
        [
            executable, "generate", "--repo", str(second_repo),
            "--output", str(missing_output),
        ],
        cwd=outside,
        expected_returncode=2,
    )
    if "起始版本" not in missing_refs.stderr or "目标版本" not in missing_refs.stderr:
        raise AssertionError("缺少版本引用时没有指出必需的起始和目标引用。")
    if missing_output.exists():
        raise AssertionError("缺少版本引用时意外写入了 Markdown。")
    assert_repository_unchanged(second_repo, runner, second_repo_snapshot)

    invalid_output = outside / "invalid ref.md"
    invalid_ref = "不存在的目标版本"
    invalid_refs = runner.run(
        [
            executable, "generate", from_ref, invalid_ref, "--repo", str(second_repo),
            "--output", str(invalid_output),
        ],
        cwd=outside,
        expected_returncode=2,
    )
    if "当前仓库可用引用" not in invalid_refs.stderr:
        raise AssertionError("无效版本引用错误没有显示仓库可用引用。")
    if from_ref not in invalid_refs.stderr or to_ref not in invalid_refs.stderr:
        raise AssertionError("无效版本引用错误没有列出实际的中文标签。")
    if "命令模板" not in invalid_refs.stderr or "START_REF TARGET_REF" not in invalid_refs.stderr:
        raise AssertionError("无效版本引用错误没有提供可复用的命令模板。")
    if invalid_output.exists():
        raise AssertionError("无效版本引用时意外写入了 Markdown。")
    assert_repository_unchanged(second_repo, runner, second_repo_snapshot)

    empty_output = outside / "empty range.md"
    empty_title = "中文空版本范围"
    empty_range = runner.run(
        [
            executable, "generate", from_ref, from_ref, "--repo", str(second_repo),
            "--title", empty_title, "--output", str(empty_output),
        ],
        cwd=outside,
    )
    empty_markdown = empty_output.read_text(encoding="utf-8")
    if not empty_markdown.startswith(f"# {empty_title}\n"):
        raise AssertionError("空范围没有生成预期标题。")
    if "此版本范围内没有提交。" not in empty_markdown:
        raise AssertionError("相同起止标签的空范围没有报告无提交。")
    if "无文件变更" not in empty_range.stdout:
        raise AssertionError("空范围没有在终端报告无文件变更。")
    assert_repository_unchanged(second_repo, runner, second_repo_snapshot)

    second_output = outside / "第二个仓库发布说明.md"
    title = "第二个项目 版本-2.1 发布说明"
    generated = runner.run(
        [
            executable, "generate", from_ref, to_ref, "--repo", str(second_repo),
            "--title", title, "--output", str(second_output),
        ],
        cwd=outside,
    )
    verify_range(
        runner,
        repo=second_repo,
        output=second_output,
        from_ref=from_ref,
        to_ref=to_ref,
        title=title,
        expected_history=second_history,
        expected_range=second_history[1:3],
    )
    ranged_commits = [
        tuple(line.split("\t", 1))
        for line in runner.git(
            second_repo, "log", "--reverse", "--format=%H%x09%s", f"{from_ref}..{to_ref}"
        ).splitlines()
    ]
    if "文件变更概览" not in generated.stdout:
        raise AssertionError("generate 没有在终端输出文件变更概览。")
    for (commit_hash, subject), filename in zip(
        ranged_commits, ("src/export.py", "docs/发布 说明.md"), strict=True
    ):
        expected_line = f"- {filename} — {subject}（{commit_hash[:7]}）"
        if expected_line not in generated.stdout:
            raise AssertionError(f"文件变更概览缺少真实路径、提交或来源哈希：{expected_line}")
    markdown = second_output.read_text(encoding="utf-8")
    if "## 文件变更概览" not in markdown or "docs/发布 说明.md" not in markdown:
        raise AssertionError("生成的 Markdown 缺少中文空格路径的文件变更概览。")
    if any(
        marker in generated.stdout or marker in markdown
        for marker in ("http://", "https://", "](")
    ):
        raise AssertionError("无远程仓库的生成结果不应包含来源 URL。")
    assert_repository_unchanged(second_repo, runner, second_repo_snapshot)
    if tree_snapshot(source) != source_snapshot:
        raise AssertionError("调用已安装 CLI 后构建源码 snapshot 发生变化。")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    temporary_root.mkdir(parents=True, exist_ok=True)
    log_directory = Path(tempfile.mkdtemp(prefix="release-notes-first-run-", dir=temporary_root))
    log_path = log_directory / "smoke.log"
    print(f"完整安装与运行日志保存在 {log_path}", flush=True)
    try:
        with log_path.open("w", encoding="utf-8") as log:
            workspace = Path(tempfile.mkdtemp(prefix="work-", dir=log_directory)).resolve()
            smoke_test(workspace, log)
    except (AssertionError, OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"首次安装演示冒烟验证失败，{error}\n完整日志保存在 {log_path}", file=sys.stderr)
        return 1
    print("首次安装演示冒烟验证通过，已验证 sdist、wheel、安装资源、演示与第二仓库的范围导出。")
    print(f"完整安装与运行日志及生成的 Markdown 正文保存在 {log_path}")
    print(f"安装环境、示例仓库与导出文件保存在 {workspace}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
