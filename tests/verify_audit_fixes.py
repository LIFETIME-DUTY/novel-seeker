# -*- coding: utf-8 -*-
"""全面审查（2026-12）确认问题的回归测试：质量闸门 / 构建 / patch / 低优先级边界。"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "scripts")
PY = sys.executable
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
ok_all = True


def run(args):
    return subprocess.run([PY] + args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=ENV, cwd=ROOT)


def check(name, cond, extra=""):
    global ok_all
    print(("[OK]   " if cond else "[FAIL] ") + name + ("" if cond else "  " + str(extra)[:400]))
    ok_all = ok_all and bool(cond)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def get_book_id(epub_path):
    with zipfile.ZipFile(epub_path) as z:
        opf = z.read("OEBPS/content.opf").decode("utf-8")
    m = re.search(r"<dc:identifier[^>]*>([^<]+)</dc:identifier>", opf)
    return m.group(1) if m else None


def rewrite_zip(src, dst, change=None, add=None):
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if change:
                data = change(info.filename, data)
            zout.writestr(info, data)
        for name, data in (add or {}).items():
            zout.writestr(name, data)


tmp = tempfile.mkdtemp(prefix="ns_audit_")
sys.path.insert(0, S)

book = os.path.join(tmp, "book")
os.makedirs(book)
chs = [
    {"num": 1, "title": "雨夜", "display": "第一章", "paragraphs": ["夜里下了一场雨。", "她坐在窗边。"]},
    {"num": 2, "title": "门", "display": "第二章", "paragraphs": ["她听见门外有人说话。", "门开了。"]},
    {"num": 3, "title": "灯", "display": "第三章", "paragraphs": ["灯亮起来了。", "她终于笑了。"]},
    {"num": 4, "title": "初秋", "display": "番外·初秋", "paragraphs": ["后来，她离开了小镇。"]},
]
chapters_path = os.path.join(book, "chapters.json")
meta_path = os.path.join(book, "book.json")
meta = {"title": "审查样书", "author": "某作者", "intro": ["这是审查用简介。"], "tags": ["测试"],
        "parts": [{"label": "上卷", "from": 1, "to": 2}, {"label": "下卷", "from": 3, "to": 4}]}
write(chapters_path, json.dumps(chs, ensure_ascii=False, indent=1))
write(meta_path, json.dumps(meta, ensure_ascii=False, indent=1))
outdir = os.path.join(tmp, "out")
os.makedirs(outdir)
r_main = run([os.path.join(S, "build_book.py"), chapters_path, "--meta", meta_path,
              "-n", "audit", "--outdir", outdir, "--no-cover"])
epub = os.path.join(outdir, "audit.epub")
txt = os.path.join(outdir, "audit.txt")
check("基础构建（meta.parts + 自定义番外 display）", r_main.returncode == 0, r_main.stdout[-200:] + r_main.stderr[-200:])

# ---------- 1. final_check --strict ----------
bad_json = os.path.join(tmp, "bad.json")
write(bad_json, json.dumps({"chapters": [{"num": 1, "display": "第1章", "title": "t", "paragraphs": ["你好,世界"]}]}, ensure_ascii=False))
r = run([os.path.join(S, "final_check.py"), bad_json, "--strict"])
check("final_check --strict 有问题返回 1", r.returncode == 1 and "半角标点" in r.stdout, f"rc={r.returncode} {r.stdout[-200:]}")
r = run([os.path.join(S, "final_check.py"), bad_json])
check("final_check 不加 --strict 仍只为诊断（0）", r.returncode == 0, f"rc={r.returncode}")
good_json = os.path.join(tmp, "good.json")
write(good_json, json.dumps({"chapters": [{"num": 1, "display": "第1章", "title": "t", "paragraphs": ["夜色很深。"]}]}, ensure_ascii=False))
r = run([os.path.join(S, "final_check.py"), good_json, "--names", "夜色", "--strict"])
check("final_check --strict 不把‘专名计数’当问题", r.returncode == 0 and "专名计数" in r.stdout, f"rc={r.returncode} {r.stdout[-200:]}")

# ---------- 2. check_reading 占位闸门 ----------
reading = os.path.join(tmp, "reading")
r = run([os.path.join(S, "read_prep.py"), chapters_path, "-o", reading])
brief = os.path.join(reading, "reading_brief.md")
r = run([os.path.join(S, "check_reading.py"), brief])
check("未填的 reading_brief 模板必须 FAIL", r.returncode == 1, f"rc={r.returncode} {r.stdout[-200:]}")
check("闸门能指出第 4/5/9 节占位",
      all(x in r.stdout for x in ("4. 叙述方式", "5. 语言与语气", "9. 三句自检")), r.stdout[-500:])
import check_reading as CR
import read_prep as RP
sec7 = CR.pick(CR.split_sections(RP.BRIEF_TEMPLATE), "留白")
check("未填的留白模板不算已填（应走 WARN）", not CR.is_filled(sec7))

# ---------- 3. --new-id 持久 ----------
id_meta = os.path.join(book, "book_newid.json")
write(id_meta, json.dumps(meta, ensure_ascii=False))
outid = os.path.join(tmp, "out_id")
os.makedirs(outid)
args = [os.path.join(S, "build_book.py"), chapters_path, "--meta", id_meta, "-n", "idbook",
        "--outdir", outid, "--no-cover"]
id_epub = os.path.join(outid, "idbook.epub")
r = run(args)
id0 = get_book_id(id_epub)
r = run(args + ["--new-id"])
id1 = get_book_id(id_epub)
meta_after = json.load(open(id_meta, encoding="utf-8"))
r = run(args)
id2 = get_book_id(id_epub)
check("--new-id 写回 meta.identifier", meta_after.get("identifier") == id1 and id1 != id0, f"{id0} -> {id1}")
check("--new-id 后普通重建保留新 id", id2 == id1 and id2 != id0, f"id1={id1} id2={id2}")

# ---------- 4. meta.parts 进 epub 两级目录 + 自定义番外 display ----------
with zipfile.ZipFile(epub) as z:
    nav = z.read("OEBPS/nav.xhtml").decode("utf-8")
nav_text = re.sub(r"<[^>]+>", " ", nav)
txt_body = open(txt, encoding="utf-8").read()
check("meta.parts：txt 有上卷/下卷", "〔上卷〕" in txt_body and "〔下卷〕" in txt_body)
check("meta.parts：epub nav 有上卷/下卷与嵌套 ol",
      "上卷" in nav_text and "下卷" in nav_text and nav.count("<ol>") == 3, f"ol={nav.count('<ol>')}")
check("meta.parts：build 打印部/卷分组", "部/卷分组" in r_main.stdout, r_main.stdout[-300:])
check("自定义番外 display 未被覆盖", "番外·初秋" in nav_text and "番外·初秋" in txt_body)
check("n_extra 按 _is_extra 统计（含 1 篇番外）", "含 1 篇番外" in txt_body)

# ---------- 5. validate_epub 新检查 ----------
r = run([os.path.join(S, "validate_epub.py"), epub, "--chapters", chapters_path, "--strict-platform"])
check("构建产物通过新校验器", r.returncode == 0 and "RESULT: PASS" in r.stdout, r.stdout[-500:] + r.stderr[-200:])

lab = os.path.join(tmp, "label.epub")
replaced = [0]
def change_label(name, data):
    if name == "OEBPS/nav.xhtml":
        s = data.decode("utf-8")
        replaced[0] = s.count("第一章　雨夜")
        s = s.replace("第一章　雨夜", "胡编的标题")
        return s.encode("utf-8")
    return data
rewrite_zip(epub, lab, change=change_label)
check("造出 nav 文案错误（替换计数=1）", replaced[0] == 1, replaced[0])
r = run([os.path.join(S, "validate_epub.py"), lab, "--chapters", chapters_path])
check("validate_epub 对目录文案不一致报 WARN", r.returncode == 0 and "WARN: 目录文案不一致" in r.stdout, r.stdout[-500:])
r = run([os.path.join(S, "validate_epub.py"), lab])
check("纯结构体检也对照 h1 报目录文案 WARN", r.returncode == 0 and "目录文案" in r.stdout and "WARN" in r.stdout, r.stdout[-400:])

ext = os.path.join(tmp, "external.epub")
def add_external(name, data):
    if name == "OEBPS/text/ch001.xhtml":
        s = data.decode("utf-8")
        return s.replace("</body>", '<a href="https://example.com/"></a>\n</body>').encode("utf-8")
    return data
rewrite_zip(epub, ext, change=add_external, add={"OEBPS/evil.txt": b"undeclared"})
r = run([os.path.join(S, "validate_epub.py"), ext])
check("validate_epub 检出外链与未声明文件",
      r.returncode == 1 and "外部引用" in r.stdout and "未声明" in r.stdout, r.stdout[-600:])

mal = os.path.join(tmp, "malformed.epub")
def break_xml(name, data):
    if name == "OEBPS/nav.xhtml":
        return data.replace(b"</nav>", b"")
    return data
rewrite_zip(epub, mal, change=break_xml)
r = run([os.path.join(S, "validate_epub.py"), mal])
check("坏 XML 干净地 FAIL 而非 traceback", r.returncode == 1 and "XML 解析失败" in r.stdout and "Traceback" not in r.stderr,
      (r.stdout[-200:] + r.stderr[-200:]))

# ---------- 6. check_part / merge_parts 防 display 篡改 ----------
parts_root = os.path.join(tmp, "parts")
pdir = os.path.join(parts_root, "p1")
os.makedirs(pdir)
for i, ch in enumerate(chs, 1):
    write(os.path.join(pdir, f"ch{i:03d}.json"),
          json.dumps({"num": ch["num"], "title": ch["title"], "paragraphs": ch["paragraphs"]}, ensure_ascii=False))
# 合法：缺 display 由 merge 继承
r = run([os.path.join(S, "check_part.py"), pdir, "1-4", "--src", chapters_path])
check("check_part 允许缺省 display（merge 可继承）", r.returncode == 0 and "RESULT: PASS" in r.stdout, r.stdout[-300:])
merged = os.path.join(tmp, "merged.json")
r = run([os.path.join(S, "merge_parts.py"), parts_root, "-o", merged, "--src", chapters_path])
check("merge_parts 正常合并", r.returncode == 0 and os.path.exists(merged), r.stdout[-200:])
# 篡改 display
f1 = os.path.join(pdir, "ch001.json")
d = json.load(open(f1, encoding="utf-8")); d["display"] = "改过的第一章"
write(f1, json.dumps(d, ensure_ascii=False))
r = run([os.path.join(S, "check_part.py"), pdir, "1-4", "--src", chapters_path])
check("check_part 拦截 display 篡改", r.returncode == 1 and "display 被改动" in r.stdout, r.stdout[-400:])
r = run([os.path.join(S, "merge_parts.py"), parts_root, "-o", merged, "--src", chapters_path])
check("merge_parts 拦截 display 篡改", r.returncode == 1 and "display 被改动" in r.stdout, r.stdout[-400:])
# 篡改 title
d["display"] = "第一章"; d["title"] = "改过的标题"
write(f1, json.dumps(d, ensure_ascii=False))
r = run([os.path.join(S, "check_part.py"), pdir, "1-4", "--src", chapters_path])
check("check_part 也拦截 title 篡改", r.returncode == 1 and "标题被改动" in r.stdout, r.stdout[-300:])

# ---------- 7. patch_epub --no-colophon / --intro-keep / 层级保留 ----------
p_no = os.path.join(tmp, "nocolophon.epub"); shutil.copyfile(epub, p_no)
r = run([os.path.join(S, "patch_epub.py"), p_no, "--no-colophon"])
with zipfile.ZipFile(p_no) as z:
    nset = z.namelist(); opf = z.read("OEBPS/content.opf").decode("utf-8"); nav1 = z.read("OEBPS/nav.xhtml").decode("utf-8")
check("--no-colophon 真删文件与 manifest/nav 引用",
      r.returncode == 0 and "OEBPS/text/colophon.xhtml" not in nset and "colophon.xhtml" not in opf and "colophon.xhtml" not in nav1,
      r.stdout[-200:])
check("--no-colophon 保留两级目录", "上卷" in nav1 and nav1.count("<ol>") == 3, f"ol={nav1.count('<ol>')}")
r = run([os.path.join(S, "validate_epub.py"), p_no, "--chapters", chapters_path])
check("--no-colophon 产物通过校验", r.returncode == 0 and "RESULT: PASS" in r.stdout, r.stdout[-400:])

p_flat = os.path.join(tmp, "flat.epub"); shutil.copyfile(epub, p_flat)
r = run([os.path.join(S, "patch_epub.py"), p_flat, "--fix-nav"])
with zipfile.ZipFile(p_flat) as z:
    nav2 = z.read("OEBPS/nav.xhtml").decode("utf-8"); ncx2 = z.read("OEBPS/toc.ncx").decode("utf-8")
check("--fix-nav 保留两级 nav/ncx",
      r.returncode == 0 and "上卷" in nav2 and nav2.count("<ol>") == 3 and 'dtb:depth" content="2"' in ncx2
      and ncx2.count("<navPoint") >= 8, f"ol={nav2.count('<ol>')} depth2={'content=\"2\"' in ncx2}")
r = run([os.path.join(S, "validate_epub.py"), p_flat, "--chapters", chapters_path])
check("--fix-nav 产物通过校验", r.returncode == 0 and "RESULT: PASS" in r.stdout, r.stdout[-400:])

p_ik = os.path.join(tmp, "introkeep.epub"); shutil.copyfile(epub, p_ik)
r = run([os.path.join(S, "patch_epub.py"), p_ik, "--intro-keep"])
check("--intro-keep 是有效动作不是死选项", r.returncode == 0, f"rc={r.returncode} {r.stderr[-200:]}")
r = run([os.path.join(S, "validate_epub.py"), p_ik])
check("--intro-keep 产物通过校验", r.returncode == 0 and "RESULT: PASS" in r.stdout, r.stdout[-300:])

# ---------- 8. auto_display 单位 ----------
import build_book as B
xs = [{"num": 1, "title": "序章", "display": "序章", "paragraphs": ["正文。"]},
      {"num": 2, "title": "初秋", "display": "番外·初秋", "paragraphs": ["正文。"]}]
B.auto_display(xs)
check("auto_display 保留自定义番外 display", xs[1]["display"] == "番外·初秋", xs[1]["display"])
ys = [{"num": 1, "title": "番外·后来", "display": "", "paragraphs": ["正文。"]}]
B.auto_display(ys)
check("auto_display 仍为缺省番外生成番外一", ys[0]["display"] == "番外一", ys[0]["display"])

# ---------- 9. normalize / make_diff ----------
import normalize as N
check("normalize 保留双省略号 …………", N.normalize_paragraph("前文…………后文") == "前文…………后文")
check("normalize 单个 … 补成 ……", N.normalize_paragraph("单个…省略") == "单个……省略")
check("normalize 不把中文域名的点变句号", N.normalize_paragraph("中文.com这个网址") == "中文.com这个网址")
check("normalize 仍把普通汉字间句点变句号", N.normalize_paragraph("你好.坏") == "你好。坏")

import make_diff as D
check("make_diff 半角逗号→全角归为标点", D.classify("你好,世界", "你好，世界") == "标点", D.classify("你好,世界", "你好，世界"))
check("make_diff 任意插字不冒称指代", D.classify("他走了。", "他轻轻走了。") != "指代", D.classify("他走了。", "他轻轻走了。"))
check("make_diff 给了 --names 才确认插入人名", D.classify("她笑了。", "她甲笑了。", {"甲"}) == "指代")

mf_before = os.path.join(tmp, "mf_before.json"); mf_after = os.path.join(tmp, "mf_after.json")
write(mf_before, json.dumps([{"num": 1, "title": "t", "display": "第1章", "paragraphs": ["正文。"], "note": ["原附言。"]}], ensure_ascii=False))
write(mf_after, json.dumps([{"num": 1, "title": "t", "display": "第1章", "paragraphs": ["正文。"], "note": ["改后附言。"]}], ensure_ascii=False))
mf_out = os.path.join(tmp, "diff.md")
r = run([os.path.join(S, "make_diff.py"), mf_before, mf_after, "-o", mf_out])
diff_text = open(mf_out, encoding="utf-8").read()
check("make_diff 把 note（作者有话要说）也计入台账", r.returncode == 0 and "附言改动 1 处" in diff_text and "1#附言" in diff_text, diff_text[:400])

# ---------- 10. final_check 误报噪声 ----------
import final_check as F
issues, _ = F.scan([{"num": 1, "display": "第1章", "paragraphs": ["公元前221—公元前207年。", "他/她说的话。"]}], [])
keys = "\n".join(issues.keys())
check("final_check 不把连接号一字线报成单个破折号", "单个破折号" not in keys, keys)
check("final_check 不把 他/她 报成站点规避符", "站点规避符残留" not in keys and "候选" in keys, keys)

# ---------- 11. 低优先级边界 ----------
import read_prep as R
try:
    R.build_outline([{"num": 1, "title": "空章", "display": "第1章", "paragraphs": []}])
    ok = True
except Exception:
    ok = False
check("read_prep 不因 0 段除零", ok)

empty_ch = os.path.join(tmp, "empty_chapters.json")
write(empty_ch, json.dumps({"chapters": []}))
r = run([os.path.join(S, "textcheck.py"), empty_ch])
check("textcheck 对空 chapters 返回 1", r.returncode == 1, f"rc={r.returncode} {r.stdout[-100:]}")

import check_txt as CT
sample_txt = os.path.join(tmp, "sample.txt")
write(sample_txt, "第一章　雨夜\n第一章的故事就发生在这里。\n第二章　门\n门开了。\n")
parsed = CT.txt_chapters(sample_txt)
check("check_txt 不把以‘第一章…’开头的正文当章节标题",
      len(parsed) == 2 and "第一章的故事就发生在这里。" in parsed[0][1], str(parsed))

print("\n" + ("ALL PASS" if ok_all else "SOME FAILED"))
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(0 if ok_all else 1)
