"""Translate a bounded inert subset of dashboard rich text. Never fetch linked assets."""
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlsplit


def escaped(text):
    return re.sub(r'([\\`*_{}\[\]()<>#+!|~])', r'\\\1', str(text))


def safe_url(url, image, approved, source_host):
    if not isinstance(url, str) or any(c.isspace() or c in '()<>\\' or ord(c) < 32 for c in url):
        return False
    try:
        parts = urlsplit(url)
        return (parts.scheme == 'https' and bool(parts.hostname) and parts.username is None
                and parts.password is None and not parts.query and not parts.fragment
                and (not image or (parts.hostname != source_host and url in approved)))
    except ValueError:
        return False


class HTMLTree(HTMLParser):
    """Read simple block/inline HTML as data. Leave custom markup for explicit review."""
    tags = {'p','div','span','b','strong','i','em','code','pre','ul','ol','li','a','img','br', *('h'+str(i) for i in range(1,7))}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.nodes=[]
        self.stack=[('',self.nodes)]
        self.gaps=[]

    def handle_starttag(self, tag, attrs):
        permitted = {'img':{'src','alt'},'a':{'href'}}.get(tag,set())
        if tag not in self.tags or any(k not in permitted for k,_ in attrs):
            self.gaps.append('Unrecognized HTML element or attribute.')
        node={'type':tag,'children':[]}
        node.update({k:v for k,v in attrs if k in permitted})
        self.stack[-1][1].append(node)
        if tag not in ('img','br'):
            self.stack.append((tag,node['children']))

    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in ('img','br'):
            self.handle_endtag(tag)

    def handle_endtag(self,tag):
        if tag in ('img','br'):
            return
        if len(self.stack)<2 or self.stack[-1][0]!=tag:
            self.gaps.append('Unbalanced HTML markup.')
        else:
            self.stack.pop()

    def handle_data(self,data):
        if not any(tag in ('pre','code') for tag,_ in self.stack):
            data=re.sub(r'\s+', ' ',data)
        if data.strip() or len(self.stack)>1:
            self.stack[-1][1].append({'text':data})


def translate(value, *, kind, approved, source_host):
    gaps = []
    def link(label, url, image=False):
        if not safe_url(url, image, approved, source_host):
            gaps.append('Image requires approved hosting and a load check.' if image else 'Link destination requires review.')
            return escaped(label)
        return ('!' if image else '') + '[' + escaped(label) + '](' + url + ')'

    def node(obj, depth=0):
        if depth > 30 or not isinstance(obj, dict):
            gaps.append('Unsupported rich-text node.')
            return ''
        if isinstance(obj.get('text'), str):
            text = escaped(obj['text'])
            if obj.get('code'):
                longest = max((len(s) for s in re.findall(r'`+',obj['text'])), default=0)
                fence = '`' * (longest + 1)
                text = fence + ' ' + obj['text'] + ' ' + fence
            if obj.get('bold'):
                text = '**' + text + '**'
            if obj.get('italic'):
                text = '*' + text + '*'
            if set(obj) - {'text','code','bold','italic'}:
                gaps.append('Text marks require review.')
            return text
        typ = obj.get('type','paragraph')
        children = obj.get('children')
        if not isinstance(children,list):
            children = []
        parts = [node(c,depth+1) for c in children]
        body = ''.join(parts)
        if typ in ('img','image'):
            return link(obj.get('alt') or obj.get('alt_text') or '', obj.get('url',obj.get('src')), True)
        if typ in ('link','a'):
            if not safe_url(obj.get('url',obj.get('href')),False,approved,source_host):
                gaps.append('Link destination requires review.')
                return body
            return '[' + body + '](' + obj.get('url',obj.get('href')) + ')'
        if typ in ('numbered-list','ol','bulleted-list','ul'):
            return '\n'.join(('1. ' if typ in ('numbered-list','ol') else '- ') + p.strip().replace('\n','\n  ') for p in parts) + '\n'
        if typ in ('list-item','li','paragraph','p','div','span'):
            return body
        if typ in ('strong','b','em','i'):
            mark='**' if typ in ('strong','b') else '*'
            return mark + body + mark
        if typ=='br':
            return '  \n'
        if typ=='pre' and len(children)==1 and children[0].get('type')=='code':
            return node({**children[0],'type':'code-block'},depth+1)
        headings = {'heading-one':1,'heading-two':2,'heading-three':3,'heading-four':4,'heading-five':5,'heading-six':6}
        if typ in headings or (isinstance(typ,str) and re.fullmatch(r'h[1-6]',typ)):
            return '#' * (headings[typ] if typ in headings else int(typ[1])) + ' ' + body
        if typ in ('code','code-block') and all(isinstance(c,dict) and isinstance(c.get('text'),str) for c in children):
            literal = ''.join(c['text'] for c in children)
            longest = max((len(s) for s in re.findall(r'`+',literal)), default=0)
            fence = '`' * max(3,longest+1)
            return fence+'\n'+literal+'\n'+fence
        gaps.append('Unsupported Slate node: ' + str(typ))
        return body

    if kind == 'slate':
        if isinstance(value,str):
            try:
                value=json.loads(value)
            except ValueError:
                return None,['Invalid Slate document.']
        if isinstance(value,dict):
            value=value.get('children',value.get('value'))
        if not isinstance(value,list):
            return None,['Invalid Slate document.']
        result='\n\n'.join(node(n) for n in value)
    elif isinstance(value,str):
        if re.search(r'<[A-Za-z/!]',value):
            parser=HTMLTree()
            parser.feed(value)
            parser.close()
            if parser.gaps or len(parser.stack)!=1:
                return None,sorted(set(parser.gaps or ['Unbalanced HTML markup.']))
            result='\n\n'.join(node(n) for n in parser.nodes).strip()
        else:
            # Markdown punctuation outside validated links remains literal source Markdown.
            chunks=[]
            for m in re.finditer(r'(!?)\[([^\[\]\n]*)\]\(([^()\s]+)\)',value):
                chunks.append((m.start(),m.end(),link(m[2],m[3],bool(m[1]))))
            pos=0
            pieces=[]
            for start,end,replacement in chunks+[(len(value),len(value),'')]:
                plain=value[pos:start]
                if re.search(r'[\[\]<>]|(?:^|\s)(?:https?://|www\.)',plain):
                    return None,['Nested/indirect Markdown links or embedded HTML require review.']
                pieces.extend([plain,replacement])
                pos=end
            result=''.join(pieces)
    else:
        return None,['Unsupported text representation.']
    if re.search(r'\{\{|\{%|\$\{',result.replace('\\','')):
        return None,['Dynamic text requires reviewed binding.']
    return result, sorted(set(gaps))


def field_style(value):
    """Recognize complete field expressions. No source template or HTML is executed or emitted."""
    if not isinstance(value,str) or len(value)>4096:
        return None
    color=re.fullmatch(r"""\s*<span\s+style=["']color:\s*(#[a-fA-F0-9]{6});?["']>\s*\{\{\s*rendered_value\s*\}\}\s*</span>\s*""",value)
    if color:
        return 'field.colors',color[1]
    progress=re.fullmatch(r"""\s*<progress\s+value=["']\{\{\s*value\s*\}\}["']\s+max=["']([1-9]\d{0,8})["']>\s*</progress>\s*""",value)
    if progress:
        return 'field.progress',{'minimum':0,'maximum':int(progress[1])}
    return None
