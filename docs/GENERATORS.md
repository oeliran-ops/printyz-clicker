# איך מוסיפים מחולל חדש לאתר

מחולל = עמוד שבו הלקוח מעצב מוצר, רואה תלת־ממד אמיתי ומזמין. היום קיימים: **קליקר שם**
(`/clicker/name`) ו**קליקר צורה** (`/clicker/shape`). בעבודה: **רולר חותמת** (`/roller`), ואחריו **ליטופן**.

> הרישום: `src/printyz_web/generators/__init__.py` (`Generator`, `register`, `get`, `for_order`, `nav_items`).
> כל הזמנה שומרת את מזהה המחולל ב־`summary["product"]`; משם נקבעים התווית, הצבעים, קובץ ההזמנה,
> קובץ ההדפסה והתפריט. (השם "generators" ולא "products": "products" הם מוצרי הגלריה.)

## העיקרון
השרת בונה את הגאומטריה האמיתית, והדפדפן רק מציג אותה. אותה תוצאת בנייה משמשת לתצוגה, לבדיקות,
לקובץ ההזמנה ולקובץ ההדפסה (Bambu), בלי חישוב כפול. כל קלט מהדפדפן נבדק בשרת מול מדיניות החנות.

```
דפדפן (templates/<x>.html + static/js/<x>.js)
   │  POST /api/<x>/preview  {בחירות הלקוח}
   ▼
generators/<x>.py: sanitize() → build (geometry/<x>…) → validate → mesh payload + מחיר
   │  POST /api/orders {product: "<x>", design, customer}
   ▼
make_order_file() → zip (.printyz-order) → טבלת orders → אימיילים → ניהול → Bambu 3MF
```

## צ'קליסט

1. **גאומטריה** — `src/printyz_clicker/geometry/<x>.py` (או תיקייה `geometry/<x>/`)
   - `@dataclass <X>Spec` עם כל הפרמטרים, ופונקציית בנייה שמחזירה אובייקט עם `parts: list[Part]`
     (ראו `geometry/builder.py: Part`), `errors` ו־`warnings`.
   - ערכים מכניים ב־`config/mechanical.py`, ומסומנים `VERIFY` עד הדפסת ניסיון.
   - חלקים קבועים, שהלקוח לא משנה, נבנים פעם אחת ונשמרים ב־cache. רק החלק המעוצב נבנה מחדש
     בכל שינוי, כדי שהתצוגה תהיה מהירה.
   - טקסט: להשתמש בכלים המשותפים (bidi לעברית, מתאר עם חורים). לא כותבים אותם מחדש.
   - טקסט ארוך מדי מחזיר שגיאה ברורה בעברית. אף פעם לא מקצרים בשקט.
   - כל חלק מודפס עובר בדיקת הדפסה: גוף תקין, אטום ובעל נפח חיובי.
2. **מוצר בשרת** — `src/printyz_web/generators/<x>.py`
   - `sanitize(data, policy)`: כל ערך מהדפדפן נבדק — גבולות, צבע מהמלאי, גופן מהרשימה.
   - `config()`, `preview()`, `make_order_file()`, `build_from_project()`.
   - `label(summary)`: שורה אחת קריאה להזמנה (ניהול, אימייל, מעקב), ו־`color_labels`.
   - מחיר: dataclass משלו שנשמר ב־`pricing["<x>"]` וניתן לעריכה בניהול. מחזיר `(total, lines)`.
3. **רישום** — `register(Generator(...))` בסוף `generators/<x>.py`, ולהוסיף את המודול ל־`_load()` ב־`generators/__init__.py`.
   ב־`Generator`: מזהה, שם, נתיב, תפריט, `label`, `color_labels`, `make_order_file`, `build_from_project` ו־`enabled`.
   התפריט, ההזמנה, הניהול ו־Bambu עובדים משם.
4. **עמוד** — `templates/<x>.html` (יורש מ־`base.html` וכולל את `_importmap.html`) ו־`static/js/<x>.js`
   שמשתמש ב־`pz-viewer` וב־`pz-ui`. העיצוב נשמר ב־`sessionStorage`.
5. **ניהול** — אזור ב־`admin/settings.html` להפעלה וכיבוי, מחירים ואפשרויות. מוצר חדש עולה **כבוי**.
6. **בדיקות**
   - `tests/test_<x>*.py`: גאומטריה אמיתית — תקינות, אטימות, ושכל פרמטר משנה את הגאומטריה (כלל 2).
   - `tests/test_web.py`: עמוד, config, preview, זרימת הזמנה מלאה, ניהול והורדת Bambu.
   - להסתכל על קובצי ה־PNG (`render/preview.py`).
7. **מסמכים** — לעדכן את `docs/WEBSITE.md` ואת הטבלה למטה.

## כלים משותפים (להשתמש בהם, לא לכתוב מחדש)
| צורך | איפה |
|---|---|
| טקסט לקווי מתאר אמיתיים, עברית מימין לשמאל, כמה שורות | `printyz_clicker/text/shaping.py`: `text_lines_sketch`, `visual_order` |
| Sketch ↔ CrossSection (Clipper) עם חורי אותיות, ו־SVG מהפוליגונים | `printyz_clicker/geometry/xsection.py` |
| Manifold (manifold3d) → Mesh לחלק | `export/mesh.py: from_manifold` → `Part(..., mesh=...)` |
| בדיקת הדפסה: אטום, נפח, חלק אחד, נכנס למדפסת | `validation/printable.py: check_printable` |
| תצוגה מפורקת: הזזה לכל חלק | `Part(..., explode=(x, y, z))` (גם בדפדפן וגם ב־PNG) |
| חלק קנוי שמוצג ולא מודפס (למשל טוש) | `Part(role="ghost", printable=False)` – שקוף בצופה |

## כללים
- לא משתמשים בקבצים של מעצבים אחרים (MakerWorld וכדומה) במוצר שנמכר. מותר ללמוד מהם מידות ורעיונות,
  והחלקים מתוכננים מחדש אצלנו.
- כל מחולל מגיע עם הדפסת ניסיון לפני שהוא עולה לאתר.

## מחוללים

| מחולל | נתיב | גאומטריה | שרת | סטטוס |
|---|---|---|---|---|
| קליקר שם | `/clicker/name` | `geometry/builder.py` | `engine.py` | באוויר |
| קליקר צורה | `/clicker/shape` | `geometry/shape_clicker.py` | `shape.py` | באוויר |
| רולר חותמת | `/roller` | `geometry/roller/`: `markers.py` (פרופיל טוש), `kit.py` (ראש, ידית, פקק, רכזת, בורג + אום), `sleeve.py` (השרוול עם העיצוב), `threads.py`, `export.py` | `generators/roller.py` | בבנייה: ערכה + שרוול מעוצב (`printyz roller-kit --text "שלום"`) |
| ליטופן | — | — | — | בהמשך |
