# -*- coding: utf-8 -*-
"""六吨工具箱 · 门窗放置

做三件事：
1) 读当前视图里 CAD 图纸（导入的 DWG）中的门窗编号文字；
2) 把编号和项目里的门 / 窗类型对上（M0821 / C1215 / FM甲1021 这类）；
3) 在离文字最近的墙上放门窗实例，可设窗台高、顶高。

没匹配上的编号，可以选一个参照类型，按编号里的尺寸新建类型再用。
"""

import io
import os
import re
import traceback

import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("WindowsBase")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("System.Xaml")

from Autodesk.Revit.DB import (
    BuiltInCategory,
    BuiltInParameter,
    CustomExporter,
    ElementId,
    FamilyInstance,
    FamilySymbol,
    FilteredElementCollector,
    IExportContext,
    IModelExportContext,
    ImportInstance,
    Level,
    TextNote,
    Transaction,
    Wall,
    XYZ,
)
from Autodesk.Revit.DB.Structure import StructuralType

from pyrevit import forms, revit, script

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

LOG_PATH = r"C:\Users\cyl\Documents\deepseek-harness\default-workspace\_门窗放置日志.txt"
MM = 304.8
DOOR_CAT = BuiltInCategory.OST_Doors
WIN_CAT = BuiltInCategory.OST_Windows
DOOR_CAT_ID = ElementId(BuiltInCategory.OST_Doors).IntegerValue


def log(text):
    try:
        line = u"[{0}] {1}\n".format(revit.timestamp() if hasattr(revit, "timestamp") else u"-", text)
    except Exception:
        line = u"{0}\n".format(text)
    try:
        f = io.open(LOG_PATH, "a", encoding="utf-8")
        f.write(line)
        f.close()
    except Exception:
        pass


def active_doc():
    d = revit.doc if revit.doc is not None else None
    if d is None and uidoc is not None:
        d = uidoc.Document
    return d


# ---------------------------------------------------------------- 文字读取
class TextCollector(IModelExportContext):
    """只关心 OnText()，其他回调一律放行。"""

    def __init__(self):
        self.items = []
        self.all_texts = []
        self.views = 0
        self.elements = 0
        self.links = 0

    # --- bool returning ---
    def Start(self):
        return True

    def IsCanceled(self):
        return False

    def OnViewBegin(self, node):
        self.views += 1
        return True

    def OnElementBegin(self, element_id):
        self.elements += 1
        return True

    def OnElementEnd(self, element_id):
        return None

    def OnInstanceBegin(self, node):
        return True

    def OnInstanceEnd(self, node):
        return None

    def OnLinkBegin(self, node):
        self.links += 1
        return True

    def OnLinkEnd(self, node):
        return None

    def OnFaceBegin(self, node):
        return True

    def OnFaceEnd(self, node):
        return None

    def OnLight(self, node):
        return None

    def OnRPC(self, node):
        return None

    def OnMaterial(self, node):
        return None

    def OnPolymesh(self, node):
        return None

    def OnCurve(self, node):
        return None

    def OnLineSegment(self, segment):
        return None

    def OnPolyline(self, node):
        return None

    def OnPolylineSegments(self, segments):
        return None

    def OnViewEnd(self, element_id):
        return None

    def Finish(self):
        return None

    # --- 重点 ---
    def OnPoint(self, node):
        return None

    def OnText(self, node):
        try:
            text = node.Text
            pos = node.Position
            if text:
                self.all_texts.append((text, pos))
                if pos is not None:
                    self.items.append((text, pos))
        except Exception:
            pass
        return None


def read_texts(view):
    """读视图里的所有文字（含导入 CAD 的文字）。"""
    collector = TextCollector()
    document = active_doc()
    try:
        exporter = CustomExporter(document, collector)
        exporter.Export(view)
    except Exception:
        log(u"CustomExporter 失败：{}".format(traceback.format_exc()))
    log(u"[scan] view={0} views={1} elements={2} links={3} texts={4}".format(
        view.Name, collector.views, collector.elements, collector.links, len(collector.all_texts)))
    return collector

def diagnose(view, collector=None):
    """扫描诊断：导出计数 + 导入/链接 CAD 列表 + 前 20 条原始文字。"""
    if collector is None:
        collector = read_texts(view)
    lines = []
    lines.append(u"视图：{0}｜导出回调：视图 {1} / 图元 {2} / 链接 {3}".format(
        view.Name, collector.views, collector.elements, collector.links))
    notes = read_text_notes(view)
    lines.append(u"读到文字：CAD 导出 {0} 条 / 分解后的文字元素 {1} 条".format(
        len(collector.all_texts), len(notes)))
    if not collector.all_texts and not notes:
        lines.append(u"→ 两条路都没读到文字。若图纸是导入的 CAD，请先选中它在 修改 面板点「分解」，"
                     u"再点一次扫描；或把编号层在 CAD 里改成「文字」重新导入。")

    samples = [t for t, p in collector.all_texts[:20]]
    if samples:
        lines.append(u"前 20 条：" + u" | ".join(samples))

    imports = FilteredElementCollector(doc, view.Id).OfClass(ImportInstance).ToElements()
    if len(imports) > 2:
        lines.append(u"本视图导入/链接的 CAD：{0} 个（下列仅示例）".format(len(imports)))
    else:
        lines.append(u"本视图导入/链接的 CAD：{0} 个".format(len(imports)))
    for item in imports[:2]:
        try:
            linked = item.IsLinked
        except Exception:
            linked = u"?"
        try:
            name = item.Name
        except Exception:
            name = u"?"
        lines.append(u"  · {0}（{1}）".format(name, u"链接" if linked else u"导入"))

    text = u"\n".join(lines)
    log(text)
    return text


# ---------------------------------------------------------------- 编号解析
CODE_RE = re.compile(u"^([A-Za-z]{1,4})[-_ ]?(\\d{2,4})([A-Za-z]?)$")
SIZE_RE = re.compile(u"(\\d{3,4})\\s*[xX*×]\\s*(\\d{3,4})")


def norm(text):
    if not text:
        return u""
    s = u""
    for ch in text:
        if ch.isalnum():
            s += ch
    return s.upper()


def safe_name(element):
    """类型名 / 族名在 IronPython 里有时取不到（AttributeError: Name），逐级兜底。"""
    if element is None:
        return u""
    try:
        name = element.Name
        if name:
            return name
    except Exception:
        pass
    for bip in (BuiltInParameter.ALL_MODEL_TYPE_NAME, BuiltInParameter.SYMBOL_NAME_PARAM):
        try:
            param = element.get_Parameter(bip)
            if param is not None:
                text = param.AsString()
                if text:
                    return text
        except Exception:
            pass
    try:
        return u"#{0}".format(element.Id.IntegerValue)
    except Exception:
        return u""


def parse_code(raw):
    """把图上的文字拆成 (编号, 宽mm, 高mm)。拆不出来返回 (None, 0, 0)。"""
    if not raw:
        return None, 0, 0
    text = raw.strip().replace(u" ", u"")
    if not text or len(text) > 24:
        return None, 0, 0
    # 直接带了 1200X1500 的，尺寸以文字为准
    w = h = 0
    m = SIZE_RE.search(text)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        text = text[:m.start()]
    m2 = CODE_RE.match(text)
    if not m2:
        return None, w, h
    code = m2.group(1) + m2.group(2) + m2.group(3)
    if not w:
        digits = m2.group(2)
        if len(digits) == 4:
            w, h = int(digits[:2]) * 100, int(digits[2:]) * 100
        elif len(digits) == 3:
            w, h = int(digits[0]) * 100, int(digits[1:]) * 100
    return code.upper(), w, h


def read_text_notes(view):
    """分解过 CAD 的图纸：文字会变成 TextNote，直接读。"""
    items = []
    try:
        notes = FilteredElementCollector(doc, view.Id).OfClass(TextNote).ToElements()
    except Exception:
        notes = []
    for note in notes:
        try:
            text = note.Text
            point = note.Coord
        except Exception:
            continue
        if text:
            items.append((text, point))
    return items


def detect(view, collector=None):
    """返回 [(code, count, position, w_mm, h_mm)]，按编号聚合取第一个位置。"""
    notes = read_text_notes(view)
    if collector is None and not notes:
        collector = read_texts(view)
    rows = list(notes)
    if collector is not None:
        rows.extend(collector.items)
    found = {}
    for text, pos in rows:
        code, w, h = parse_code(text)
        if not code:
            continue
        if code in found:
            found[code][1] += 1
        else:
            found[code] = [code, 1, pos, w, h]
    return sorted(found.values(), key=lambda row: row[0])


# ---------------------------------------------------------------- 类型匹配
def door_window_symbols(document=None):
    d = document or doc
    result = []
    for cat in (DOOR_CAT, WIN_CAT):
        collector = FilteredElementCollector(d).OfCategory(cat).OfClass(FamilySymbol)
        for symbol in collector:
            result.append(symbol)
    result.sort(key=lambda s: norm(safe_name(s)))
    return result


def only_latin(text):
    """只留字母数字，中文/符号全去掉：防火门 甲级 M1021 -> M1021。"""
    out = u""
    for ch in (text or u""):
        if ch.isalnum() and ord(ch) < 128:
            out += ch
    return out.upper()


def match_symbol(code, symbols):
    ncode = norm(code)
    latin = only_latin(code)
    if not ncode:
        return None
    exact, prefix, contains = None, None, None
    for symbol in symbols:
        nname = norm(safe_name(symbol))
        if not nname:
            continue
        if nname == ncode:
            exact = symbol
            break
        if prefix is None and nname.startswith(ncode):
            prefix = symbol
        if contains is None and ncode in nname:
            contains = symbol
    if exact or prefix or contains:
        return exact or prefix or contains

    # 退一步：只比「字母+数字」形态，再退一步只比数字
    if latin:
        for symbol in symbols:
            nname = only_latin(safe_name(symbol))
            if nname and (nname == latin or nname.endswith(latin) or nname.startswith(latin)):
                return symbol
    digits = u"".join([ch for ch in ncode if ch.isdigit()])
    if digits and len(digits) >= 3:
        for symbol in symbols:
            nname = only_latin(safe_name(symbol))
            if digits in nname:
                return symbol
    return None


# ---------------------------------------------------------------- 找墙
def all_walls(document=None):
    d = document or doc
    walls = []
    for wall in FilteredElementCollector(d).OfClass(Wall):
        try:
            curve = wall.Location.Curve
        except Exception:
            continue
        if curve is None:
            continue
        walls.append(wall)
    return walls


def curve_of(wall):
    try:
        return wall.Location.Curve
    except Exception:
        return None


def nearest_wall(point, walls, max_mm=1500.0):
    """在 XY 平面里找离点最近的墙，返回 (wall, 投影点, 距离mm)。"""
    best = (None, None, 1e9)
    limit = max_mm / MM
    for wall in walls:
        curve = curve_of(wall)
        if curve is None:
            continue
        try:
            proj = curve.Project(XYZ(point.X, point.Y, curve.GetEndPoint(0).Z))
        except Exception:
            continue
        if proj is None:
            continue
        dist = proj.Distance
        if dist < best[2]:
            best = (wall, proj.XYZPoint, dist)
    if best[2] * MM > max_mm:
        return None, None, best[2] * MM
    return best[0], best[1], best[2] * MM


def level_of(view):
    try:
        if view is not None and view.GenLevel is not None:
            return view.GenLevel
    except Exception:
        pass
    levels = FilteredElementCollector(doc).OfClass(Level).ToElements()
    if not levels:
        return None
    return sorted(levels, key=lambda l: l.Elevation)[0]


# ---------------------------------------------------------------- 放置
def has_instance_near(point, tol_mm=150.0):
    tol = tol_mm / MM
    collector = FilteredElementCollector(doc).OfCategory(DOOR_CAT).WhereElementIsNotElementType()
    others = FilteredElementCollector(doc).OfCategory(WIN_CAT).WhereElementIsNotElementType()
    for group in (collector, others):
        for element in group:
            try:
                p = element.Location.Point
            except Exception:
                continue
            if (p - point).GetLength() < tol:
                return True
    return False


def set_double(instance, bip, value_ft):
    try:
        param = instance.get_Parameter(bip)
        if param is not None and not param.IsReadOnly:
            param.Set(value_ft)
            return True
    except Exception:
        pass
    return False


def place_symbol(symbol, wall, point, sill_mm=0.0, head_mm=0.0, code=u""):
    """在墙上放一个门窗；返回 (ok, message)。"""
    if not symbol.IsActive:
        try:
            symbol.Activate()
            doc.Regenerate()
        except Exception:
            return False, u"类型 {0} 无法激活".format(safe_name(symbol))
    try:
        instance = doc.Create.NewFamilyInstance(point, symbol, wall, StructuralType.NonStructural)
    except Exception:
        return False, traceback.format_exc().splitlines()[-1]
    if instance is None:
        return False, u"创建返回空"
    is_door = False
    try:
        is_door = instance.Category.Id.IntegerValue == DOOR_CAT_ID
    except Exception:
        pass
    if not is_door and sill_mm > 0:
        set_double(instance, BuiltInParameter.INSTANCE_SILL_HEIGHT_PARAM, sill_mm / MM)
    if head_mm > 0:
        set_double(instance, BuiltInParameter.INSTANCE_HEAD_HEIGHT_PARAM, head_mm / MM)
    if code:
        try:
            mark = instance.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)
            if mark is not None and not mark.IsReadOnly:
                mark.Set(code)
        except Exception:
            pass
    return True, u""


def do_place(items, symbols, params, dry_run=False):
    """items: detect() 的返回值；逐个放置。"""
    walls = all_walls()
    level = level_of(uidoc.ActiveView)
    made, skipped, failed = 0, [], []
    z = level.Elevation if level is not None else 0.0

    transaction = Transaction(doc, u"门窗放置")
    transaction.Start()
    try:
        for code, count, pos, w_mm, h_mm in items:
            symbol = match_symbol(code, symbols)
            if symbol is None:
                skipped.append(u"{0}（没有同名类型）".format(code))
                continue
            pt = XYZ(pos.X, pos.Y, z)
            wall, proj, dist = nearest_wall(pt, walls, params.get("max_mm", 1500.0))
            if wall is None:
                skipped.append(u"{0}（{1:.0f}mm 内没有墙）".format(code, dist))
                continue
            insert = XYZ(proj.X, proj.Y, z)
            if has_instance_near(insert):
                skipped.append(u"{0}（该位置已经有门窗）".format(code))
                continue
            if dry_run:
                made += 1
                continue
            ok, message = place_symbol(
                symbol,
                wall,
                insert,
                params.get("sill_mm", 900.0),
                params.get("head_mm", 0.0),
                code,
            )
            if ok:
                made += 1
            else:
                failed.append(u"{0}：{1}".format(code, message))
        if dry_run:
            transaction.RollBack()
        else:
            transaction.Commit()
    except Exception:
        transaction.RollBack()
        failed.append(traceback.format_exc().splitlines()[-1])
    return made, skipped, failed


def do_replace(items, symbols, params):
    """把已经放好的门窗，按编号换成匹配类型，并重设窗台高。"""
    targets = []
    for element in uidoc.Selection.GetElementIds():
        instance = doc.GetElement(element)
        if isinstance(instance, FamilyInstance):
            targets.append(instance)
    if not targets:
        return 0, [u"先选中要替换的门窗（可多选）"]

    changed, failed = 0, []
    transaction = Transaction(doc, u"门窗按编号替换")
    transaction.Start()
    try:
        for instance in targets:
            code = u""
            try:
                param = instance.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)
                if param is not None:
                    code = param.AsString() or u""
            except Exception:
                pass
            if not code:
                failed.append(u"{0}：没有编号（标记为空）".format(instance.Id.IntegerValue))
                continue
            symbol = match_symbol(code, symbols)
            if symbol is None:
                failed.append(u"{0}：没有同名类型".format(code))
                continue
            try:
                if not symbol.IsActive:
                    symbol.Activate()
                    doc.Regenerate()
                instance.ChangeTypeId(symbol.Id)
                head = params.get("head_mm", 0.0)
                if head > 0:
                    set_double(instance, BuiltInParameter.INSTANCE_HEAD_HEIGHT_PARAM, head / MM)
                changed += 1
            except Exception:
                failed.append(u"{0}：{1}".format(code, traceback.format_exc().splitlines()[-1]))
        transaction.Commit()
    except Exception:
        transaction.RollBack()
        failed.append(traceback.format_exc().splitlines()[-1])
    return changed, failed


def create_type(code, w_mm, h_mm, base_symbol):
    """复制参照类型 -> 改名 -> 改宽高。返回 (symbol, message)。"""
    transaction = Transaction(doc, u"新建门窗类型")
    transaction.Start()
    try:
        new_symbol = base_symbol.Duplicate(code)
        doc.Regenerate()
        for bip, value in ((BuiltInParameter.FAMILY_WIDTH_PARAM, w_mm),
                           (BuiltInParameter.FAMILY_HEIGHT_PARAM, h_mm)):
            if value <= 0:
                continue
            try:
                param = new_symbol.get_Parameter(bip)
                if param is not None and not param.IsReadOnly:
                    param.Set(value / MM)
            except Exception:
                pass
        transaction.Commit()
        return new_symbol, u"已新建类型 {0}（{1}×{2}）".format(code, w_mm, h_mm)
    except Exception:
        transaction.RollBack()
        return None, traceback.format_exc().splitlines()[-1]


# ---------------------------------------------------------------- 界面
XAML = u"""<Window
    xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
    xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
    Title="门窗放置" Height="720" Width="780"
    WindowStartupLocation="CenterScreen" ResizeMode="CanResize"
    Background="#FFF6FBF8" FontFamily="Microsoft YaHei UI" FontSize="13">
  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <TextBlock Grid.Row="0" Text="① 从当前视图的 CAD 图纸里读编号（也可以手动点编号）"
               FontWeight="Bold" Margin="0,0,0,6"/>

    <StackPanel Grid.Row="1" Orientation="Horizontal" Margin="0,0,0,8">
      <Button x:Name="btnScan" Content="扫描当前视图" Width="132" Height="30"/>
      <TextBlock Text="  最大找墙距离" VerticalAlignment="Center"/>
      <TextBox x:Name="maxBox" Text="1500" Width="70" Height="28" Margin="6,0,0,0"
               VerticalContentAlignment="Center"/>
      <TextBlock Text="mm" VerticalAlignment="Center" Margin="4,0,0,0"/>
      <TextBlock Text="   窗台高" VerticalAlignment="Center"/>
      <TextBox x:Name="sillBox" Text="900" Width="70" Height="28" Margin="6,0,0,0"
               VerticalContentAlignment="Center"/>
      <TextBlock Text="mm" VerticalAlignment="Center" Margin="4,0,0,0"/>
      <TextBlock Text="   顶高(0=用类型)" VerticalAlignment="Center"/>
      <TextBox x:Name="headBox" Text="0" Width="70" Height="28" Margin="6,0,0,0"
               VerticalContentAlignment="Center"/>
    </StackPanel>

    <TextBlock Grid.Row="2" Text="② 识别结果（编号 / 数量 / 匹配到的类型）"
               FontWeight="Bold" Margin="0,4,0,6"/>

    <ListBox Grid.Row="3" x:Name="codeList" Height="240"
             ScrollViewer.VerticalScrollBarVisibility="Auto"/>

    <StackPanel Grid.Row="4" Margin="0,10,0,0">
      <TextBlock Text="③ 未匹配的编号：选一行 → 选参照类型 → 填宽高 → 新建类型"
                 FontWeight="Bold" Margin="0,0,0,6"/>
      <StackPanel Orientation="Horizontal">
        <TextBlock Text="参照类型" VerticalAlignment="Center"/>
        <ComboBox x:Name="baseBox" Width="300" Height="28" Margin="6,0,0,0"
                  VerticalContentAlignment="Center"/>
        <TextBlock Text="宽" VerticalAlignment="Center" Margin="10,0,0,0"/>
        <TextBox x:Name="wBox" Text="0" Width="64" Height="28" Margin="4,0,0,0"
                 VerticalContentAlignment="Center"/>
        <TextBlock Text="高" VerticalAlignment="Center" Margin="8,0,0,0"/>
        <TextBox x:Name="hBox" Text="0" Width="64" Height="28" Margin="4,0,0,0"
                 VerticalContentAlignment="Center"/>
        <Button x:Name="btnNewType" Content="新建类型" Width="96" Height="30" Margin="10,0,0,0"/>
      </StackPanel>
    </StackPanel>

    <Grid Grid.Row="5" Margin="0,12,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock x:Name="statusText" Grid.Column="0" Text="准备就绪。" VerticalAlignment="Center"
                 TextWrapping="Wrap" Foreground="#FF4B5A6A"/>
      <Button x:Name="btnManual" Grid.Column="1" Content="手动点墙放置" Width="126" Height="32"
              Margin="8,0,0,0"/>
      <Button x:Name="btnPlaceAll" Grid.Column="2" Content="放置全部" Width="110" Height="32"
              Margin="8,0,0,0" FontWeight="Bold"/>
      <Button x:Name="btnPlaceOne" Grid.Column="3" Content="放置选中" Width="110" Height="32"
              Margin="8,0,0,0"/>
      <Button x:Name="btnClose" Grid.Column="4" Content="关闭" Width="96" Height="32"
              Margin="8,0,0,0"/>
    </Grid>
  </Grid>
</Window>"""


class DoorWindowWindow(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.items = []
        self.symbols = door_window_symbols()
        self._fill_base_types()
        self._wire()

    def _wire(self):
        self.FindName("btnScan").Click += self.guard(self.on_scan)
        self.FindName("btnPlaceAll").Click += self.guard(self.on_place_all)
        self.FindName("btnPlaceOne").Click += self.guard(self.on_place_one)
        self.FindName("btnManual").Click += self.guard(self.on_manual)
        self.FindName("btnNewType").Click += self.guard(self.on_new_type)
        self.FindName("btnClose").Click += self.guard(self.on_close)

    def guard(self, handler):
        def wrapper(sender, args):
            try:
                handler(sender, args)
            except Exception:
                message = traceback.format_exc()
                log(message)
                forms.alert(u"操作出错：\n{0}".format(message.splitlines()[-1]))
        return wrapper

    def _fill_base_types(self):
        box = self.FindName("baseBox")
        box.Items.Clear()
        for symbol in self.symbols:
            box.Items.Add(u"{0} / {1}".format(safe_name(symbol.Family), safe_name(symbol)))
        if box.Items.Count:
            box.SelectedIndex = 0

    def _value(self, name, default):
        try:
            text = self.FindName(name).Text.strip()
            return float(text) if text else default
        except Exception:
            return default

    def _params(self):
        return {
            "max_mm": self._value("maxBox", 1500.0),
            "sill_mm": self._value("sillBox", 900.0),
            "head_mm": self._value("headBox", 0.0),
        }

    def _match_name(self, code):
        symbol = match_symbol(code, self.symbols)
        return safe_name(symbol) if symbol is not None else u"—— 未匹配 ——"

    def _refresh_list(self):
        box = self.FindName("codeList")
        box.Items.Clear()
        for code, count, pos, w_mm, h_mm in self.items:
            size = u""
            if w_mm and h_mm:
                size = u"  {0}×{1}".format(int(w_mm), int(h_mm))
            box.Items.Add(u"{0}  ×{1}{2}   →  {3}".format(code, count, size, self._match_name(code)))
        if box.Items.Count:
            box.SelectedIndex = 0

    def _selected_codes(self):
        box = self.FindName("codeList")
        picked = []
        for index in box.SelectedItems:
            code = self.items[box.Items.IndexOf(index)][0]
            picked.append(code)
        if not picked and box.SelectedIndex >= 0:
            picked.append(self.items[box.SelectedIndex][0])
        return picked

    def _report(self, made, skipped, failed):
        lines = [u"放置成功 {0} 个".format(made)]
        if skipped:
            lines.append(u"跳过 {0} 个：".format(len(skipped)))
            lines.extend(skipped[:12])
        if failed:
            lines.append(u"失败 {0} 个：".format(len(failed)))
            lines.extend(failed[:8])
        self.FindName("statusText").Text = u"\n".join(lines)
        log(u" | ".join(lines))

    def on_scan(self, sender, args):
        view = uidoc.ActiveView
        self.collector = read_texts(view)
        self.diagnosis = diagnose(view, self.collector)
        self.items = detect(view, self.collector)
        self._refresh_list()
        if not self.items:
            self.FindName("statusText").Text = (
                u"这个视图里没读到编号。\n" + getattr(self, "diagnosis", u"")
                + u"\n（诊断已写入 _门窗放置日志.txt）")
        else:
            matched = len([i for i in self.items if match_symbol(i[0], self.symbols)])
            self.FindName("statusText").Text = u"识别到 {0} 种编号，其中 {1} 种能对上类型。".format(
                len(self.items), matched)

    def on_place_all(self, sender, args):
        if not self.items:
            self.FindName("statusText").Text = u"先点【扫描当前视图】。"
            return
        made, skipped, failed = do_place(self.items, self.symbols, self._params())
        self._report(made, skipped, failed)

    def on_place_one(self, sender, args):
        codes = self._selected_codes()
        if not codes:
            self.FindName("statusText").Text = u"先在列表里选一个编号。"
            return
        subset = [item for item in self.items if item[0] in codes]
        made, skipped, failed = do_place(subset, self.symbols, self._params())
        self._report(made, skipped, failed)

    def on_manual(self, sender, args):
        """手动模式：先选类型，再在墙上连续点，点一个放一个，Esc 结束。"""
        index = self.FindName("baseBox").SelectedIndex
        if index < 0 or index >= len(self.symbols):
            self.FindName("statusText").Text = u"先在【参照类型】里选一个门窗类型（它就是要点上去的类型）。"
            return
        symbol = self.symbols[index]
        params = self._params()
        level = level_of(uidoc.ActiveView)
        z = level.Elevation if level is not None else 0.0
        walls = all_walls()

        made, failed = 0, []
        self.Hide()
        transaction = Transaction(doc, u"手动放置门窗")
        transaction.Start()
        try:
            while True:
                try:
                    point = uidoc.Selection.PickPoint(u"点到墙上（可连续点，Esc 结束）")
                except Exception:
                    break
                wall, proj, dist = nearest_wall(XYZ(point.X, point.Y, z), walls, params.get("max_mm", 1500.0))
                if wall is None:
                    failed.append(u"离墙太远（{0:.0f}mm）".format(dist))
                    continue
                ok, message = place_symbol(
                    symbol, wall, XYZ(proj.X, proj.Y, z),
                    params.get("sill_mm", 900.0), params.get("head_mm", 0.0), u"")
                if ok:
                    made += 1
                else:
                    failed.append(message)
            transaction.Commit()
        except Exception:
            transaction.RollBack()
            failed.append(traceback.format_exc().splitlines()[-1])
        finally:
            self.Show()

        text = u"手动放置 {0} 个".format(made)
        if failed:
            text += u"；失败 {0} 个：{1}".format(len(failed), u" / ".join(failed[:3]))
        self.FindName("statusText").Text = text
        log(text)

    def on_new_type(self, sender, args):
        codes = self._selected_codes()
        if not codes:
            self.FindName("statusText").Text = u"先在列表里选一个编号。"
            return
        code = codes[0]
        index = self.FindName("baseBox").SelectedIndex
        if index < 0 or index >= len(self.symbols):
            self.FindName("statusText").Text = u"先选一个参照类型。"
            return
        item = [row for row in self.items if row[0] == code][0]
        w_mm = self._value("wBox", item[3] or 0)
        h_mm = self._value("hBox", item[4] or 0)
        if w_mm <= 0 or h_mm <= 0:
            self.FindName("statusText").Text = u"宽高要大于 0（可按编号 M0821 自动推：800×2100）。"
            return
        symbol, message = create_type(code, w_mm, h_mm, self.symbols[index])
        if symbol is not None:
            self.symbols = door_window_symbols()
            self._fill_base_types()
            self._refresh_list()
        self.FindName("statusText").Text = message
        log(message)

    def on_close(self, sender, args):
        self.Close()


def main():
    window = DoorWindowWindow()
    window.ShowDialog()


try:
    main()
except Exception:
    detail = traceback.format_exc()
    try:
        log(detail)
    except Exception:
        pass
    forms.alert(u"门窗放置出错：\n{0}".format(detail.splitlines()[-1]))
