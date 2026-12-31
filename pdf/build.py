#!/usr/bin/env python3
"""이력서 md를 리멤버 이력서 배치의 HTML과 PDF로 만든다.

사용법: python3 pdf/build.py [지원 분야]

지원 분야는 이력서를 분야별로 나눴을 때만 적는다. 예: python3 pdf/build.py 교육

문장은 저장소 루트의 이력서 md에서 읽는다. md에 없는 인적 사항, 학력,
자격증은 아래 PROFILE에 적는다. 결과물은 이 폴더에 md와 같은 이름으로 생긴다.
"""

import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# 끝나지 않은 기간에 쓸 수 있는 말
ONGOING = ("재직 중", "재직중", "진행 중", "진행중", "현재")

PROFILE = {
    "name": "{이름}",
    "phone": "{전화번호}",
    "email": "{이메일}",
    "school": "{학교}",
    "degree": "{학위 / 전공}",
    "school_period": "{입학 연도 ~ 졸업 연도}",
    "certificates": ["{자격증}"],
}


def nfc(text):
    """macOS에서 자모가 풀린 한글 파일 이름도 같은 글자로 비교한다."""
    return unicodedata.normalize("NFC", text)


def find_source(variant):
    """지원 분야에 맞는 최신 이력서를 찾는다. 분야별 파일이 없으면 공통본을 쓴다."""
    found = {}
    for path in ROOT.glob("*.md"):
        match = re.fullmatch(r"이력서_(?:(.+)_)?v(\d+(?:\.\d+)*)", nfc(path.stem))
        if match:
            version = tuple(map(int, match[2].split(".")))
            found.setdefault(match[1], []).append((version, path))
    if not found:
        sys.exit("저장소 루트에서 이력서_v{n}.md를 찾지 못했습니다.")

    if variant in found:
        key = variant
    elif None in found:
        key = None
    elif variant is None and len(found) == 1:
        key = next(iter(found))
    else:
        sys.exit(f"지원 분야를 골라 주세요: {', '.join(sorted(k for k in found if k))}")
    return max(found[key])[1]


def split_blocks(lines, prefix):
    """prefix로 시작하는 제목마다 (제목, 그 아래 줄들)로 나눈다."""
    blocks = []
    for line in lines:
        if line.startswith(prefix):
            blocks.append((line[len(prefix):].strip(), []))
        elif blocks:
            blocks[-1][1].append(line)
    return blocks


def parse_intro(lines, variant):
    """소개의 문장들. 소제목으로 나눴으면 지원 분야로 시작하는 소제목을 고른다."""
    blocks = split_blocks(lines, "### ")
    if len(blocks) > 1:
        titles = ", ".join(title for title, _ in blocks)
        if variant is None:
            sys.exit(f"소개가 여러 벌입니다. 지원 분야를 적어 주세요. 소개 소제목: {titles}")
        blocks = [b for b in blocks if b[0].startswith(variant)]
        if len(blocks) != 1:
            sys.exit(f"'{variant}'에 맞는 소개를 하나로 고르지 못했습니다. 소개 소제목: {titles}")
    if blocks:
        lines = blocks[0][1]
    intro = [re.sub(r"^- ", "", l).strip() for l in lines if l.strip()]
    if not intro:
        sys.exit("소개가 비어 있습니다.")
    return intro


def parse_entries(lines):
    """경력이나 프로젝트 섹션을 항목별로 나눈다."""
    entries = []
    for title, body in split_blocks(lines, "### "):
        head = []
        for line in body:
            if line.startswith("#### "):
                break
            if line.strip():
                head.append(line.strip())
        if len(head) < 2:
            sys.exit(f"'{title}' 아래에 회사나 프로젝트 이름과 기간을 차례로 적어 주세요.")
        company, period, overview = head[0], head[1], head[2:]

        projects = []
        for name, block in split_blocks(body, "#### "):
            paragraphs = [l.strip() for l in block if l.strip() and not l.startswith("- ")]
            bullets = [l[2:].strip() for l in block if l.startswith("- ")]
            projects.append({"name": name, "paragraphs": paragraphs, "bullets": bullets})

        entries.append({
            "role": title,
            "company": company,
            "period": period,
            "months": months_of(period),
            "overview": overview,
            "projects": projects,
        })
    return entries


def parse(md, variant):
    top = dict(split_blocks(md.splitlines(), "## "))
    intro = parse_intro(top.get("소개", []), variant)
    careers = parse_entries(top.get("경력", []))
    projects = parse_entries(top.get("프로젝트", []))
    if not careers and not projects:
        sys.exit("경력이나 프로젝트를 하나 이상 적어 주세요.")
    return intro, careers, projects


def months_of(period):
    """'2023.12 ~ 2025.06'의 개월 수. 시작한 달과 끝난 달을 모두 센다.

    '2024.01 ~ 재직 중'처럼 끝나지 않은 기간은 이번 달까지 센다.
    """
    start, _, end = (part.strip() for part in period.partition("~"))
    if end in ONGOING:
        end = f"{date.today():%Y.%m}"
    dates = [re.fullmatch(r"(\d{4})\.(0?[1-9]|1[0-2])", text) for text in (start, end)]
    if all(dates):
        (y1, m1), (y2, m2) = (map(int, d.groups()) for d in dates)
        months = (y2 - y1) * 12 + (m2 - m1) + 1
        if months > 0:
            return months
    sys.exit(f"기간을 읽지 못했습니다: '{period}'. '2024.01 ~ 2024.12'나 '2024.01 ~ 재직 중'으로 적어 주세요.")


def length_text(months):
    years, rest = divmod(months, 12)
    parts = []
    if years:
        parts.append(f"{years}년")
    if rest:
        parts.append(f"{rest}개월")
    return " ".join(parts)


def e(text):
    return html.escape(text, quote=False)


def render_entry(c):
    out = [f"""<article class="career">
<div class="career-head">
<div><h3>{e(c['company'])}</h3><p class="role">{e(c['role'])}</p></div>
<div class="period"><p class="dates">{e(c['period'])}</p><p class="length">{length_text(c['months'])}</p></div>
</div>"""]
    out.extend(f"<p>{e(line)}</p>" for line in c["overview"])
    for proj in c["projects"]:
        out.append(f'<div class="project">\n<h4>{e(proj["name"])}</h4>')
        out.extend(f"<p>{e(line)}</p>" for line in proj["paragraphs"])
        if proj["bullets"]:
            out.append("<ul>")
            out.extend(f"<li>{e(line)}</li>" for line in proj["bullets"])
            out.append("</ul>")
        out.append("</div>")
    out.append("</article>")
    return out


def render(intro, careers, projects):
    p = PROFILE
    intro_items = "\n".join(f"<li>{e(line)}</li>" for line in intro)
    out = []
    out.append(f"""<header class="profile">
<h1>{e(p['name'])}</h1>
<dl class="contact">
<dt>전화번호</dt><dd>{e(p['phone'])}</dd>
<dt>이메일</dt><dd><a href="mailto:{e(p['email'])}">{e(p['email'])}</a></dd>
</dl>
<ul class="intro">
{intro_items}
</ul>
</header>""")

    if careers:
        total = length_text(sum(c["months"] for c in careers))
        out.append(f'<section class="section">\n<div class="label"><h2>경력</h2><p>총 {total}</p></div>')
        for c in careers:
            out.extend(render_entry(c))
        out.append("</section>")

    if projects:
        out.append('<section class="section">\n<div class="label"><h2>프로젝트</h2></div>')
        for c in projects:
            out.extend(render_entry(c))
        out.append("</section>")

    out.append(f"""<section class="section">
<div class="label"><h2>학력</h2></div>
<div class="simple-head">
<div><h3>{e(p['school'])}</h3><p class="role">{e(p['degree'])}</p></div>
<p class="dates">{e(p['school_period'])}</p>
</div>
</section>""")

    if p["certificates"]:
        out.append('<section class="section">\n<div class="label"><h2>자격증</h2></div>')
        out.extend(f'<p class="plain">{e(name)}</p>' for name in p["certificates"])
        out.append("</section>")

    css = (HERE / "style.css").read_text(encoding="utf-8")
    body = "\n".join(out)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>{e(p['name'])} 이력서</title>
<style>
{css}</style>
</head>
<body>
{body}
</body>
</html>
"""


def find_chrome():
    """설치된 Chrome이나 Edge를 찾는다. 환경 변수 CHROME에 경로를 적으면 그것을 쓴다."""
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]

    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(key)
        if base:
            candidates.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
            candidates.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    for path in candidates:
        if os.path.exists(path):
            return path

    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        path = shutil.which(name)
        if path:
            return path
    sys.exit("Chrome이나 Edge를 찾지 못했습니다. 환경 변수 CHROME에 실행 파일 경로를 적어 주세요.")


def to_pdf(html_path, pdf_path):
    chrome = find_chrome()
    browser_data = tempfile.mkdtemp()
    try:
        subprocess.run(
            [
                chrome,
                "--headless",
                "--disable-gpu",
                f"--user-data-dir={browser_data}",
                "--no-pdf-header-footer",
                f"--print-to-pdf={pdf_path}",
                html_path.as_uri(),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        # Windows에서는 Chrome이 파일을 늦게 놓아 줄 때가 있어 지우지 못해도 넘어간다.
        shutil.rmtree(browser_data, ignore_errors=True)


def main():
    variant = nfc(sys.argv[1]) if len(sys.argv) > 1 else None
    source = find_source(variant)
    intro, careers, projects = parse(source.read_text(encoding="utf-8"), variant)

    stem = nfc(source.stem)
    if variant and not stem.startswith(f"이력서_{variant}_v"):
        stem = f"{stem}_{variant}"
    html_path = HERE / f"{stem}.html"
    pdf_path = HERE / f"{stem}.pdf"
    html_path.write_text(render(intro, careers, projects), encoding="utf-8")
    to_pdf(html_path, pdf_path)
    print(f"완료: pdf/{html_path.name}, pdf/{pdf_path.name}")


if __name__ == "__main__":
    main()
