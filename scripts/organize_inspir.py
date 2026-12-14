#!/usr/bin/env python3
"""인스퍼(Inspir) 관련 파일·폴더를 한 폴더로 모으고 중복·불필요 파일을 휴지통으로 보낸다.

기본은 미리보기(dry-run)이며 아무것도 바꾸지 않는다. 실제 실행은 --apply.
삭제 대신 ~/.Trash 로 옮기므로 Finder 휴지통에서 되돌릴 수 있다.

사용:
    python3 organize_inspir.py            # 미리보기
    python3 organize_inspir.py --apply    # 실행
"""
import argparse
import hashlib
import os
import shutil
import sys
import time
import unicodedata
from pathlib import Path

HOME = Path.home()
TARGET = HOME / "Desktop" / "인스퍼_Inspir"
ICLOUD = HOME / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
SEARCH_ROOTS = [HOME / "Desktop", HOME / "Documents", HOME / "Downloads", ICLOUD]
KEYWORDS = ["인스퍼", "inspir"]
JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
JUNK_PREFIXES = ("~$", ".~lock", "._")
JUNK_SUFFIXES = (".tmp", ".crdownload", ".part")
SKIP_DIRS = {"Library", ".Trash", "node_modules", ".git"}
TRASH = HOME / ".Trash"

APPLY = False
LOG_PREFIX = "인스퍼_정리_로그"
log_lines = []
trashed = set()


def log(msg):
    print(msg)
    log_lines.append(msg)


def norm(s):
    return unicodedata.normalize("NFC", s).lower()


def matches(name):
    if norm(name).startswith(norm(LOG_PREFIX)):
        return False
    n = norm(name)
    return any(k in n for k in KEYWORDS)


def is_junk(name):
    return name in JUNK_NAMES or name.startswith(JUNK_PREFIXES) or name.lower().endswith(JUNK_SUFFIXES)


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    stem, suf, i = p.stem, p.suffix, 2
    while True:
        c = p.with_name(f"{stem} ({i}){suf}")
        if not c.exists():
            return c
        i += 1


def to_trash(p: Path, why):
    log(f"  [휴지통] {p}  ({why})")
    trashed.add(p)
    if APPLY:
        shutil.move(str(p), str(unique_path(TRASH / p.name)))


def move(src: Path, dst: Path):
    log(f"  [이동] {src}  →  {dst}")
    if APPLY:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))


def sha256(p: Path):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def same_file(a: Path, b: Path):
    try:
        return a.stat().st_size == b.stat().st_size and sha256(a) == sha256(b)
    except OSError:
        return False


def find_candidates():
    """대상 폴더 밖에서 이름에 키워드가 있는 최상위 파일·폴더를 찾는다."""
    target_r = TARGET.resolve()
    found, seen = [], set()
    for root in SEARCH_ROOTS:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            d = Path(dirpath)
            if d.resolve() == target_r or target_r in d.resolve().parents:
                dirnames[:] = []
                continue
            keep = []
            for dn in dirnames:
                p = d / dn
                if dn in SKIP_DIRS or dn.endswith((".app", ".photoslibrary")):
                    continue
                if p.resolve() == target_r:
                    continue
                if matches(dn):
                    found.append(p)  # 폴더째 가져오므로 안으로 들어가지 않음
                else:
                    keep.append(dn)
            dirnames[:] = keep
            for fn in filenames:
                if matches(fn) and not is_junk(fn):
                    found.append(d / fn)
    out = []
    for p in found:
        r = p.resolve()
        if r not in seen:
            seen.add(r)
            out.append(p)
    return out


def merge_into(src: Path, dst: Path):
    """src(파일/폴더)를 dst 위치로 합친다. 같은 이름 충돌 시 내용이 같으면 src를 버리고, 다르면 이름을 바꿔 보관."""
    if not dst.exists():
        move(src, dst)
        return
    if src.is_dir() and dst.is_dir():
        log(f"  [폴더 통합] {src}  ⇒  {dst}")
        for child in sorted(src.iterdir()):
            merge_into(child, dst / child.name)
        if APPLY:
            try:
                left = [c for c in src.iterdir() if not is_junk(c.name)]
                if not left:
                    to_trash(src, "통합 후 빈 폴더")
            except FileNotFoundError:
                pass
        else:
            log(f"  [휴지통] {src}  (통합 후 빈 폴더)")
        return
    if src.is_file() and dst.is_file() and same_file(src, dst):
        to_trash(src, f"중복: {dst.name} 와 내용 동일")
        return
    move(src, unique_path(dst))


def all_files(p: Path):
    if p.is_file():
        yield p
    elif p.is_dir():
        yield from (f for f in p.rglob("*") if f.is_file())


def dedupe_target(extra=()):
    """대상 폴더 전체에서 내용이 같은 파일을 찾아 하나만 남긴다.
    미리보기에서는 아직 옮기지 않은 후보(extra)도 함께 본다."""
    files = list(all_files(TARGET)) if TARGET.exists() else []
    for c in extra:
        files.extend(all_files(c))
    by_size = {}
    for p in files:
        if p in trashed or p.name.startswith(LOG_PREFIX):
            continue
        if not p.is_symlink():
            if is_junk(p.name):
                to_trash(p, "불필요(임시/시스템 파일)")
                continue
            by_size.setdefault(p.stat().st_size, []).append(p)
    for size, files in by_size.items():
        if len(files) < 2 or size == 0:
            continue
        by_hash = {}
        for f in files:
            try:
                by_hash.setdefault(sha256(f), []).append(f)
            except OSError as e:
                log(f"  [건너뜀] {f}: {e}")
        for group in by_hash.values():
            if len(group) < 2:
                continue
            # 이름이 짧고(“복사본”, “(2)” 없는 쪽) 오래된 파일을 원본으로 남김
            group.sort(key=lambda f: (TARGET not in f.parents, len(f.name), f.stat().st_mtime))
            keep = group[0]
            for dup in group[1:]:
                to_trash(dup, f"중복: {keep} 와 내용 동일")


def remove_empty_dirs():
    if not TARGET.exists():
        return
    for d in sorted((p for p in TARGET.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        try:
            if not any(c for c in d.iterdir() if not is_junk(c.name)):
                to_trash(d, "빈 폴더")
        except FileNotFoundError:
            pass


def main():
    global APPLY
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="실제로 실행 (없으면 미리보기)")
    APPLY = ap.parse_args().apply

    log(f"=== 인스퍼 정리 {'실행' if APPLY else '미리보기(변경 없음)'} — {time.strftime('%Y-%m-%d %H:%M')} ===")
    log(f"대상 폴더: {TARGET}")
    if APPLY:
        TARGET.mkdir(parents=True, exist_ok=True)

    log("\n[1] 대상 폴더 밖의 인스퍼 관련 항목 이동/통합")
    cands = find_candidates()
    if not cands:
        log("  (없음)")
    for p in cands:
        merge_into(p, TARGET / p.name)

    log("\n[2] 중복·불필요 파일 정리")
    dedupe_target(() if APPLY else cands)

    log("\n[3] 빈 폴더 정리")
    remove_empty_dirs()

    if not APPLY:
        log("\n미리보기입니다. 목록을 확인한 뒤 --apply 로 실행하세요.")
    logfile = HOME / "Desktop" / f"{LOG_PREFIX}_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    logfile.write_text("\n".join(log_lines), encoding="utf-8")
    print(f"\n로그: {logfile}")


if __name__ == "__main__":
    if sys.platform != "darwin":
        print("macOS에서 실행하세요.")
        sys.exit(1)
    main()
