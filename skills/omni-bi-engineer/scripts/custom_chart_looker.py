"""Looker migration rules for calendar dates. Never import or execute chart code."""
import json
import re


DISPLAY_ZONES = ('UTC', 'America/Chicago')
TEXT_TYPES = ('string', 'text', 'varchar', 'character varying')
# Scoped to calendar label expressions, not offsets used for comparisons or numeric axes.
DAY_SHIFT = re.compile(
    r'\b(?:utcdate|date|getDate|getUTCDate)\s*\([^;\n]*?\)\s*[+-]\s*1(?![\d.])'
    r'|\b(?:utcOffset|timeOffset)\s*\(\s*["\']day["\']\s*,[^;\n]+,\s*[+-]?1\s*\)'
    r'|[+-]\s*86400000\b')


def typed_fields(fields, field_type):
    """A projected [date] is a calendar day even if its base column is a timestamp."""
    result = {}
    for name, raw in fields.items():
        meta = dict(raw) if isinstance(raw, dict) else {'type': raw}
        timeframe = str(meta.get('timeframe', '')).lower().strip('[]')
        projection = str(name).lower().endswith('[date]')
        base = field_type({k:v for k,v in meta.items() if k != 'timeframe'})
        source = field_type(meta.get('looker_type') or meta.get('source_type'))
        if base == 'unknown' and source != 'unknown':
            base = source
        if projection and timeframe and timeframe != 'date':
            base = 'unknown'
        elif projection or timeframe == 'date':
            if base in TEXT_TYPES:
                meta['lost_calendar_type'] = True
            elif base in ('timestamp','date','unknown'):
                base = 'date'
            else:
                base = 'unknown'
        elif source == 'date' and base in TEXT_TYPES:
            meta['lost_calendar_type'] = True
        elif source in ('date','timestamp') and base != source:
            base = 'unknown'
        # Normalize the resolved type once for both the compiler and the inventory.
        result[name] = {**{k:v for k,v in meta.items() if k not in ('column_type','datatype','timeframe')},
                        'type':base}
    return result


def references(field):
    quoted = '(?:' + re.escape(json.dumps(field)) + '|' + re.escape("'" + field.replace("'", "\\'") + "'") + ')'
    bracket = r'\[\s*' + quoted + r'\s*\]'
    attr = r'\.' + re.escape(field) + r'(?![\w$])' if re.fullmatch(r'[a-zA-Z_$][\w$]*',field) else r'(?!)'
    return re.compile(r'\b[A-Za-z_$][\w$]*\s*(?:\.\s*column\s*\(\s*' + quoted + r'\s*\)(?:\s*\[\s*(?:\d+|\w+)\s*\])?'
                      r'|(?:\.\s*data\s*\[\s*(?:\d+|\w+)\s*\]\s*)?(?:' + bracket + '|' + attr + r'))')


def local_parses(text, refs, declarations):
    """Recognize only complete, single-use ISO-to-local idioms in existing text-input modules."""
    reads = set()
    for match in refs.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        # Permit an optional String() wrapper only as part of the proven conversion.
        wrapped = re.search(r'\bString\s*\(\s*$', before)
        if wrapped:
            close = re.match(r'\s*\)', after)
            if not close:
                continue
            before, after = before[:wrapped.start()], after[close.end():]
        # A single-use const holding the ISO string can feed the same local idioms.
        alias = re.search(r'\bconst\s+(\w+)\s*=\s*$',before)
        if alias and re.match(r'\s*;',after):
            name = r'\b'+re.escape(alias[1])+r'\b'
            uses = list(re.finditer(name,text))
            if len(uses) != 2 or uses[1].start() <= match.end() or not wrapped:
                continue
            before, after = text[:uses[1].start()], text[uses[1].end():]
        if (re.search(r'\bnew\s+Date\s*\(\s*$', before) and
                re.match(r"""\s*\.replace\s*\(\s*/-/g\s*,\s*['"]/['"]\s*\)\s*\)""", after)):
            reads.add(match.span())
            continue
        if not re.match(r"""\s*\.split\(\s*["']-["']\s*\)\s*\.map\(\s*Number\s*\)\s*;""",after):
            continue
        unpack = re.search(r'\bconst\s*\[\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*\]\s*=\s*$',before)
        if unpack:
            names = unpack.groups()
            if len(set(names)) == 3 and all(len(re.findall(r'\b'+n+r'\b',text)) == 2 for n in names):
                if re.search(r'\bnew\s+Date\s*\(\s*%s\s*,\s*%s\s*-\s*1\s*,\s*%s\s*\)' % names, after):
                    reads.add(match.span())
                    declarations.add(unpack.span())
            continue
        parts = re.search(r'\bconst\s+(\w+)\s*=\s*$', before)
        if not parts:
            continue
        var = re.escape(parts[1])
        if len(re.findall(r'\b'+var+r'\b', text)) != 4:
            continue
        if re.search(r'\bnew\s+Date\s*\(\s*'+var+r'\[0\]\s*,\s*'+var+r'\[1\]\s*-\s*1\s*,\s*'+var+r'\[2\]\s*\)',after):
            reads.add(match.span())
    return reads


def check_js(text, typed, fields, path, flag):
    for field, kind in typed.items():
        if kind == 'timestamp':
            zone = fields[field].get('display_zone')
            if zone not in DISPLAY_ZONES:
                flag('timestamp.unverified', path, field, 'Declare UTC or America/Chicago on the bound timestamp.')
            else:
                for read in references(field).finditer(text):
                    if not (re.search(r'\boaaTimestampLabel\s*\(\s*$',text[:read.start()]) and
                            re.match(r'\s*,\s*' + re.escape(json.dumps(zone)) + r'\s*\)',text[read.end():])):
                        flag('timestamp.unverified',path,field,'Bind the timestamp label to its declared zone.',
                             text.count('\n',0,read.start())+1)
    if 'date' in typed.values():
        for match in re.finditer(r"""\b(?:new\s+Date|Date\s*\.\s*parse)\s*\(\s*(?:["']\d{4}-\d\d-\d\d["']|str)\s*\)""",text):
            flag('date.unsafe_cast',path,None,'Remove the unqualified ISO-day parser or fallback.',
                 text.count('\n',0,match.start())+1)
        for match in DAY_SHIFT.finditer(text):
            flag('date.label_offset',path,None,'Remove the calendar-day adjustment.',text.count('\n',0,match.start())+1)
        if re.search(r"""\.\s*column\s*\(\s*(?!\s|['"])""",text):
            flag('date.unverified',path,None,'Dynamic column lookup requires review.')


def check_axis(node, states, loc, flag):
    axis = node.get('axis')
    expr = axis.get('labelExpr') if isinstance(axis, dict) else None
    field = node.get('field')
    if not isinstance(expr, str) or not isinstance(field, str):
        return
    field = field.replace('\\.', '.')
    if states.get(field) in ('date','normalized','text_date'):
        match = DAY_SHIFT.search(expr)
        if match:
            flag('date.label_offset', (*loc,'axis','labelExpr'), field,
                 'Remove the calendar-day adjustment.',expr.count('\n',0,match.start())+1)
