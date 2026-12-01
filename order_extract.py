"""order_extract: tách tin nhắn đặt hàng tiếng Việt (Zalo/Facebook) thành bảng. Quy tắc, không cần API/AI ngoài.
Mỗi dòng/đoạn cách nhau bằng dòng trống hoặc xuống dòng là một đơn. Xuất CSV: don, khach, sdt, mon, so_luong, don_gia, thanh_tien, dia_chi, ghi_chu.
Chạy: python order_extract.py tin_nhan.txt > don.csv"""
import csv, io, re, sys

PHONE = re.compile(r"(?<!\d)(?:\+?84|0)(?:[ 	.\-]?\d){8,10}(?!\d)")
TITLE = r"(?:anh|chị|chi|cô|co|chú|chu|bạn|ban|em|bác|bac)"
PRICE = r"(?:\d+(?:[.,]\d{3})+\s*(?:đ|₫|vnd|vnđ|d)?|\d+(?:[.,]\d+)?\s*(?:nghìn|ngàn|triệu|tr|k)(?![^\W\d_])(?:\s*\d{1,3})?|\d+\s*(?:đ|₫|vnd|vnđ))"
ADDR = re.compile(r"(?:nhận\s+(?:hàng\s+)?(?:tại|ở)|giao(?:\s+(?:đến|tới|tại|về|hàng|den|toi|tai|ve|hang))?|ship(?:\s+(?:đến|tới|về|den|toi|ve))?|gửi\s+(?:(?:qua|về|đến|tới)\s+)?(?:bưu điện\s+)?|địa chỉ(?:\s+nhận)?|dia chi|đ/c|(?<![^\n])đc(?:\s+(?:mới|moi))?|(?<![^\n])dc\b|dc(?=\s*[:\d]))\s*[:\-]?\s*(?P<a>.+)$", re.I | re.S)
NOTE = re.compile(r"(?:ghi chú|note|lưu ý)\s*[:\-]?\s*(?P<n>.+)$", re.I | re.S)
SEG = re.compile(r"[,;+\n]|\s+[-–]\s+|\s+và\s+|\s+va\s+", re.I)
ITEM = re.compile(rf"^\D*?(?P<qty>\d+)\s*(?P<unit>kg|lít|lit|l)?\s+(?P<name>.+?)\s*(?:giá|gia|@|:|=)?\s*(?P<price>{PRICE})(?P<per>\s*/\s*\w+)?(?:\s+(?:nhé|nha|nhe|ạ|với|giúp))*\s*[.!]?\s*$", re.I)
LABEL = re.compile(r"^\s*(?:[-•*]\s|[^\d\W][\w ]{0,15}:)")  # dòng dạng nhãn/gạch đầu dòng => đơn nhiều dòng
FIELDLAB = re.compile(r"^\s*(?:họ tên|tên|khách|kh|sdt|sđt|đt|đc|đ/c|dc|địa chỉ|dia chi|sp|mon|món)\b\s*(?:mới|moi)?\s*:", re.I)  # nhãn trường: dòng có >=2 nhãn là MỘT đơn dù thiếu SĐT
NOQTY = re.compile(rf"^(?P<name>[^\d\W][^\d]*?)\s*(?:giá|gia|@|:|=)?\s*(?P<price>{PRICE})\s*(?:/\s*\w+)?\s*[.!]?\s*$", re.I)
FILL = re.compile(r"^(?:đặt|mua|lấy|order|cho)\s+", re.I)


def parse_money(s):
    """'150k'->150000, '1tr2'->1200000, '1.250.000đ'->1250000, '2,5tr'->2500000. None nếu không đọc được."""
    t = s.lower().replace("₫", "đ").strip()
    m = re.fullmatch(r"(\d+)\s*(?:tr|triệu)\s*(\d{1,3})?", t)
    if m:
        frac = m.group(2)
        return int(m.group(1)) * 1_000_000 + (int(frac) * {1: 100_000, 2: 10_000, 3: 1_000}[len(frac)] if frac else 0)
    m = re.fullmatch(r"(\d+)[.,](\d+)\s*(?:tr|triệu)", t)
    if m:
        return round(float(f"{m.group(1)}.{m.group(2)}") * 1_000_000)
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:k|nghìn|ngàn)", t)
    if m:
        return round(float(m.group(1).replace(",", ".")) * 1000)
    m = re.fullmatch(r"(\d+(?:[.,]\d{3})*)\s*(?:đ|vnd|vnđ|d)?", t)
    if m:
        return int(re.sub(r"[.,]", "", m.group(1)))
    return None


UNITW = r"(?:cái|chiếc|hộp|bao|thùng|bộ|cây|chai|gói|ly|phần|set|cặp|đôi)"


def _norm_qty_price(body):
    """Chuẩn hóa 3 dạng hay gặp về 'SL tên giá_đơn_vị': 'tên x2 = 70k' và 'tên 2 cái = 100k' (dấu '=' là TỔNG -> chia số lượng), 'tên 1tr2 x1' (giá đơn vị đứng trước xN)."""
    body = re.sub(rf"\(\s*({PRICE})\s*(?:/\s*\w+)?\s*\)", r"\1", body)   # '(150k/cái)' -> '150k'
    def _split(m):  # dòng có >=2 giá = nhiều món ngăn dấu phẩy/+ -> mỗi món một dòng
        ln = m.group(0)
        if len(re.findall(PRICE, ln, re.I)) < 2: return ln
        parts = re.split(r"(\s*[,;+]\s+|\s*\+\s*|(?<=\w{3})\.\s+(?=[A-ZĐÀ-Ỹa-z]{2,}))", ln)
        out = [parts[0]]
        for sep, seg in zip(parts[1::2], parts[2::2]):
            if re.search(PRICE, seg, re.I) and re.search(PRICE, out[-1], re.I): out.append("\n" + seg)   # đoạn có giá -> món mới
            elif sep.strip() == ".": out.append("\n" + seg)
            else: out.append(sep + seg)                                                            # không có giá (địa chỉ, ghi chú) -> ghép lại
        return "".join(out)
    body = re.sub(r"(?m)^.*$", _split, body)
    def unit(total_s, qty):
        total = parse_money(total_s)
        if total is None or qty <= 0: return None
        return total // qty if total % qty == 0 else None
    def a(m):  # tên xN = tổng
        q = int(m.group(2)); u = unit(m.group(3), q)
        return f"{q} {m.group(1).strip()} {u}đ" if u is not None else m.group(0)
    def b(m):  # tên N cái = tổng
        q = int(m.group(2)); u = unit(m.group(3), q)
        return f"{q} {m.group(1).strip()} ({m.group(4)}) {u}đ" if u is not None else m.group(0)
    def c(m):  # tên GIÁ xN
        return f"{int(m.group(3))} {m.group(1).strip()} {m.group(2)}"
    body = re.sub(rf"(?im)^([^\d\n=][^\n=]*?)\s+x\s*(\d{{1,3}})\s*=\s*({PRICE})\s*[.!]?\s*$", a, body)
    body = re.sub(rf"(?im)^([^\d\n=][^\n=]*?)\s+(\d{{1,3}})\s*({UNITW})\s*=\s*({PRICE})\s*[.!]?\s*$",
                  lambda m: b(type("M", (), {"group": lambda s, i, m=m: {0: m.group(0), 1: m.group(1), 2: m.group(2), 3: m.group(4), 4: m.group(3)}[i]})()), body)
    body = re.sub(rf"(?im)^([^\d\n=][^\n=]*?)\s+({PRICE})\s+x\s*(\d{{1,3}})\s*[.!]?\s*$", c, body)
    body = re.sub(rf"(?im)^([^\d\n=:][^\n=:]*?)\s+x\s*(\d{{1,3}})\s*{UNITW}?\s*,\s*({PRICE}(?:\s*/\s*\w+)?)\s*[.!]?\s*$", lambda m: f"{int(m.group(2))} {m.group(1).strip()} {m.group(3)}", body)
    body = re.sub(rf"(?im)^([^\d\n=:][^\n=:]*?)\s+({PRICE})\s+x\s*(\d{{1,3}})\s*{UNITW}\s*[.!]?\s*$", lambda m: f"{int(m.group(3))} {m.group(1).strip()} {m.group(2)}", body)
    body = re.sub(rf"(?im)^([^\d\n=:][^\n=:]*?)\s+x\s*(\d{{1,3}})\s*(?:giá|gia)\s*({PRICE})\s*[.!]?\s*$", lambda m: f"{int(m.group(2))} {m.group(1).strip()} {m.group(3)}", body)
    body = re.sub(rf"(?im)^([^\d\n=:][^\n=:]*?)\s+(\d{{1,3}})\s*{UNITW}\s+({PRICE})\s*[.!]?\s*$", lambda m: f"{int(m.group(2))} {m.group(1).strip()} {m.group(3)}", body)
    def d(m):  # 'tên: 1 cái 150k' / 'tên: x2, 150k/cái'  -> 'SL tên GIÁ'
        name = re.sub(r"^.*\bsang\s+", "", m.group(1).strip(), flags=re.I)
        return f"{int(m.group(2) or m.group(3) or 1)} {name} {m.group(4)}"
    body = re.sub(rf"(?im)^([^\d\n=:][^\n=:]*?)\s*:\s*(?:(\d{{1,3}})\s*{UNITW}?|x\s*(\d{{1,3}}),?)\s+({PRICE}(?:\s*/\s*\w+)?)\s*[.!]?\s*$", d, body)
    body = re.sub(rf"(?im)^([^\d\n=:][^\n=:]*?)\s+x\s*(\d{{1,3}})\s*,\s*({PRICE}(?:\s*/\s*\w+)?)\s*[.!]?\s*$", lambda m: f"{int(m.group(2))} {m.group(1).strip()} {m.group(3)}", body)
    return body


def parse_order(text):
    o = {"khach": "", "sdt": "", "items": [], "dia_chi": "", "ghi_chu": ""}
    body = text.strip()
    body = re.sub(r"(?im)^\s*(?:sp|sản phẩm|san pham|đặt|món|mon)\s*:\s*", "", body)
    body = re.sub(r"(?m)^\s*[-•*]\s+", "", body)
    body = re.sub(r"(?i)\b(?:nhớ\s+|nho\s+)?(?:đổi|doi|sửa|sua)\s+(?:địa chỉ|dia chi|đc|dc)\s*(?:mới|moi)?\s*:?", " ", body)
    body = _norm_qty_price(body)
    body = re.sub(r"(?<![\w])(\d{1,3})\s*x\s+(?=\D)", r"\1 ", body, flags=re.I)  # '2x cafe' -> '2 cafe'
    body = re.sub(r"([^\d\n,;+]+?)\s+x(\d{1,3})\s*[-–:=@]?\s*(?=\d)", r"\2 \1 ", body, flags=re.I)  # 'banh x2 - 320k' -> '2 banh 320k'
    ml = re.search(r"(?im)^\s*(?:họ tên|họ và tên|ho ten|tên khách(?: hàng)?|ten khach|tên|ten|khách|khach|kh|t)\s*:\s*([^\n;]+)", body)
    if ml:
        o["khach"] = ml.group(1).strip()
        body = body[:ml.start()] + body[ml.end():]
    n = NOTE.search(body)
    if n:
        o["ghi_chu"] = n.group("n").strip()
        body = body[:n.start()]
    p = PHONE.search(body)
    if p:
        digits = re.sub(r"[\s.\-]", "", p.group(0))
        o["sdt"] = "0" + digits[3:] if digits.startswith("+84") else ("0" + digits[2:] if digits.startswith("84") else digits)
        before = body[:p.start()]
        m = re.match(rf"\s*({TITLE})\s+([^\d,;:\-]+?)\s*$", before, re.I)
        o["khach"] = m.group(0).strip() if m else o["khach"]
        body = (before if not m else "") + " " + body[p.end():]
    body = re.sub(r"(?:sdt|sđt|số điện thoại|so dien thoai|đt)[ \t]*:?", " ", body, flags=re.I)
    if re.search(r"\b(?:ship\s+)?cod\b", body, re.I):  # COD là hình thức thu tiền, không phải địa chỉ
        body = re.sub(r"\b(?:ship\s+)?cod\b", " ", body, flags=re.I)
        o["ghi_chu"] = (o["ghi_chu"] + " COD").strip()
    if not o["khach"]:
        m = re.match(rf"\s*({TITLE})\s+([^\d,;:\-]+?)\s+(?:đặt|mua|lấy|order|cho)\b", body, re.I)
        if m:
            o["khach"] = f"{m.group(1)} {m.group(2)}".strip()
    a = ADDR.search(body)
    if not a:  # 'về Tiền Giang' (chữ hoa sau 'về' = địa danh; tránh 'hỏi về giá')
        a = re.search(r"\bvề\s+(?P<a>[A-ZĐÀ-Ỹ][^\d\n]*)$", body)
    if not a:  # địa chỉ trần sau giá: "... 500k 45 Hue" (số + chữ, không còn số nào sau đó)
        a = re.search(rf"(?<=\s)(?P<a>\d+[^\d\n]*[^\d\s])\s*$", body[:0] + body) if re.search(rf"(?:{PRICE})\s+\d+[^\d\n]*[^\d\s]\s*$", body, re.I) else None
    rest, a_start = "", (a.start() if a else 0)
    a_txt = a.group("a") if a else ""
    if a and "\n" in a_txt.strip():  # nhãn nhiều dòng: địa chỉ chỉ là dòng của nó, phần sau trả về body
        a_txt, rest = a_txt.strip().split("\n", 1)
    if a:
        addr = re.sub(r"^(?:cho\s+(?:em|mình|anh|chị|tôi)\s*)?(?:ở|tại)?\s*", "", a_txt.strip(" .,;"), flags=re.I)
        addr = re.sub(r"(?:\s+(?:nhé|nha|nhe|ạ|shop|sdt|sđt|số điện thoại|so dien thoai|đt))+\s*$", "", addr, flags=re.I).strip(" .,;")
        mc = re.search(r"[,;.]?\s*\b(?:gọi|goi|liên hệ|lien he|call)\b.*$", addr, re.I)
        if mc:  # lời dặn sau địa chỉ -> ghi chú
            o["ghi_chu"] = (o["ghi_chu"] + " " + mc.group(0).strip(" ,;.")).strip()
            addr = addr[:mc.start()].strip(" .,;")
        if re.match(r"(?:(?:e |em )?(?:ib|nhắn|nhan|inbox)\b|gửi sau|sau\b|hỏa tốc|nhanh|gấp|trong ngày|ngay|tận nơi|tại nhà|đến nhà)", addr, re.I):  # tốc độ giao, không phải địa chỉ
            o["ghi_chu"] = (o["ghi_chu"] + " " + addr).strip()
            addr = ""
        if re.match(r"(?:\(|chưa|chua|tí\b|tý\b|lát|lúc nữa|để sau|gửi sau|gui sau|nhắn sau|nhan sau|em (?:ghi|gửi|gui|nhắn)|shop (?:lấy|lay|gọi|goi))", addr, re.I):  # chưa có địa chỉ
            o["ghi_chu"] = (o["ghi_chu"] + " " + addr).strip(); addr = ""
        o["dia_chi"] = addr
        body = body[:a_start] + "\n" + rest
    for seg in SEG.split(body):
        m = ITEM.match(seg.strip())
        if not m:  # món không ghi số lượng ('kẹp tóc 35k', 'serum 1tr2') => SL 1, trừ dòng phí/tổng/ship/cọc
            m2 = NOQTY.match(seg.strip())
            if m2 and not re.search(r"\b(?:ship|cod|ck|cọc|coc|tổng|tong|phí|phi|freeship|đã|da)\b", m2.group("name"), re.I):
                price = parse_money(m2.group("price"))
                if price is not None:
                    o["items"].append({"mon": m2.group("name").strip(" ,;-+:"), "so_luong": 1, "don_gia": price, "thanh_tien": price})
            continue
        name = FILL.sub("", m.group("name").strip(" ,;-+"))
        price = parse_money(m.group("price"))
        qty = int(m.group("qty"))
        if m.group("unit"):
            name = f"{name} ({m.group('unit').lower()})"
            if not m.group("per"):  # '50kg xi mang 1tr2': giá mỗi kg hay cả đơn? không đoán, nhắc người duyệt
                o["ghi_chu"] = (o["ghi_chu"] + " GIÁ CÓ THỂ LÀ TỔNG, KHÔNG PHẢI /" + m.group("unit").lower()).strip()
        if name and price is not None:
            o["items"].append({"mon": name, "so_luong": qty, "don_gia": price, "thanh_tien": qty * price})
    return o


def to_rows(text):
    rows = []
    chunks = []
    for para in re.split(r"\n\s*\n", text):
        lines = [l for l in para.split("\n") if l.strip()]
        nph = len(PHONE.findall(para))
        if len(lines) > 1 and ((nph == 1 and (sum(bool(LABEL.match(l)) for l in lines) >= 2 or sum(bool(FIELDLAB.match(l)) for l in lines) >= 1)) or (nph == 0 and sum(bool(FIELDLAB.match(l)) for l in lines) >= 2)):  # đơn nhiều dòng (1 SĐT) -> gộp
            chunks.append("\n".join(lines))
        else:
            chunks.extend(lines)
    for i, c in enumerate(chunks, 1):
        o = parse_order(c)
        if not o["items"]:
            rows.append({"don": i, "khach": o["khach"], "sdt": o["sdt"], "mon": "", "so_luong": "", "don_gia": "",
                         "thanh_tien": "", "dia_chi": o["dia_chi"], "ghi_chu": "KHÔNG ĐỌC ĐƯỢC MÓN: " + c.strip()[:80]})
        for it in o["items"]:
            rows.append({"don": i, "khach": o["khach"], "sdt": o["sdt"], **it, "dia_chi": o["dia_chi"], "ghi_chu": o["ghi_chu"]})
    return rows


FIELDS = ["don", "khach", "sdt", "mon", "so_luong", "don_gia", "thanh_tien", "dia_chi", "ghi_chu", "canh_bao"]


def add_warnings(rows):
    """Cột canh_bao: đơn có thể sai/thiếu để người duyệt xem lại (không im lặng bỏ qua)."""
    for r in rows:
        w = []
        if not r.get("mon"):
            w.append("không đọc được món")
        else:
            if not r.get("sdt"): w.append("thiếu SĐT")
            if not r.get("dia_chi"): w.append("thiếu địa chỉ")
            if not r.get("khach"): w.append("thiếu tên khách")
            if not r.get("thanh_tien"): w.append("thiếu giá/thành tiền")
        r["canh_bao"] = "; ".join(w)
    return rows


def to_xlsx(rows, path):
    """Xuất .xlsx (cần openpyxl); dòng có cảnh báo tô vàng. Trả về số dòng cần duyệt."""
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill, Font
    wb = Workbook(); ws = wb.active; ws.title = "Don hang"
    ws.append(FIELDS)
    for c in ws[1]: c.font = Font(bold=True)
    yellow = PatternFill("solid", fgColor="FFF2CC"); n = 0
    for r in add_warnings(rows):
        ws.append([r.get(k, "") for k in FIELDS])
        if r["canh_bao"]:
            n += 1
            for c in ws[ws.max_row]: c.fill = yellow
    for col, width in zip("ABCDEFGHIJ", (6, 18, 14, 30, 9, 12, 12, 34, 24, 28)): ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    wb.save(path)
    return n


def to_csv(rows):
    f = io.StringIO()
    w = csv.DictWriter(f, fieldnames=FIELDS)
    add_warnings(rows)
    w.writeheader()
    w.writerows(rows)
    return f.getvalue()


if __name__ == "__main__":
    # python order_extract.py tin_nhan.txt            -> CSV ra màn hình
    # python order_extract.py tin_nhan.txt don.xlsx   -> Excel, dòng cần duyệt tô vàng
    sys.stdout.reconfigure(encoding="utf-8")
    with open(sys.argv[1], encoding="utf-8") as fh:
        rows = to_rows(fh.read())
    if len(sys.argv) > 2 and sys.argv[2].lower().endswith(".xlsx"):
        n = to_xlsx(rows, sys.argv[2]); print(f"Đã ghi {sys.argv[2]}: {len(rows)} dòng, {n} dòng cần duyệt (tô vàng)")
    else:
        sys.stdout.write(to_csv(rows))

