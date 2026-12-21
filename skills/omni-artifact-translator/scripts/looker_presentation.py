"""Build a source-linked presentation contract. Native encoding and rendered acceptance are separate."""
import importlib.util
from pathlib import Path
import re
from urllib.parse import urlsplit


def sibling(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name+'.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


S = sibling('looker_visual_settings')
M = sibling('looker_parity_mapping')
T = sibling('looker_visual_text')
CHECKS = {
    'QA-2':'Account for captured source settings and any unqualified behavior.',
    'CH-1':'Read back the complete chart spec and verify nonempty marks and the intended axis, color and labels.',
    'CH-2':'Compare titles, tick visibility and series assignments on both axes.',
    'CH-3':'Compare ordered text categories and line point sequence, including the top horizontal bar.',
    'CH-4':'Compare date ticks, gaps and calendar dates across timezones.',
    'CH-5':'Compare visible stack sequence, then change pivot membership and repeat.',
    'CH-6':'Check hidden series and pivots in marks and tooltips while dependent calculations remain correct.',
    'CH-7':'Check gridlines against physical axes and chart orientation.',
    'CH-8':'Compare bar spacing, width and continuous-time gaps.',
    'CH-9':'Toggle and restore a legend series without changing saved data.',
    'CH-10':'Compare stack-total labels with independent sums; exclude helper values.',
    'CH-11':'Compare chart percent-of-total denominators without presentation total rows.',
    'CH-12':'Compare explicit series/pivot colors and palette after reordering.',
    'CH-13':'Compare pie geometry and legend percentages; qualify an owner-selected fallback if needed.',
    'CH-15':'Verify the source legend title, including blank or suppressed titles, on the native chart.',
    'TB-1':'Compare visible headers, hidden fields and dependent calculations.',
    'TB-2':'Compare ordered headers and sorted rows, including table calculations.',
    'TB-3':'Verify pivot and transpose axes, headers, cells and totals.',
    'TB-4':'Compare rule priority, threshold boundaries, NULLs and color-scale stops.',
    'TB-5':'Compare alignment, bold, wrapping and truncation at both widths.',
    'TB-6':'Compare totals visibility and arithmetic before and after row hiding.',
    'TB-7':'Compare table stretch and fixed-width layouts.',
    'TB-8':'Compare cell bars and colors; preserve the legacy table appearance.',
    'KP-1':'Check a single visible title and accessible name.',
    'KP-2':'Check value, progress/target bar or comparison line, including zero and NULL targets.',
    'KP-3':'Check color thresholds and readable values on both sides of each boundary.',
    'KP-4':'Check numeric precision, units and long labels in narrow KPI tiles.',
    'TX-1':'Confirm only intentionally visible rich-text headings appear.',
    'TX-2':'Verify approved image loads and meaningful alternate text.',
    'TX-3':'Check headings, lists, links, emphasis and literal code blocks.',
    'TX-4':'Check long and nested text for clipping or internal scrolling.',
    'TX-5':'Verify any field-level HTML translation and its data dependencies.',
    'TX-6':'Verify one inert note in the intended location, including visibility and expansion behavior.',
    'LY-1':'Compare title visibility for each placement.',
    'LY-2':'Verify a single merged tile, primary result, keys, grain, unmatched rows, totals and restricted access.',
    'LY-3':'Check clipping and intended scrolling at 1280 and 1440 CSS pixels.',
    'FM-1':'Compare negative, zero and large display values, units and unchanged raw numbers.',
    'FM-2':'Compare date formats across tables and axes and across timezone boundaries.',
    'FM-3':'Compare visible labels, aliases and any shown view-name prefix.',
    'FL-1':'Select, change and clear the parent; inspect child suggestions and result scope as a restricted user.',
    'FL-2':'Compare the fixed predicate in initial, populated and cleared control states.',
    'FL-3':'Compare NULL, zero and empty-string cases under effective access.',
}


class Receipt:
    def __init__(self):
        self.rows = {}
        self.operations = []
        self.requirements = {}
        self.handoffs = []
        self.binding = None

    def check(self, rule):
        self.requirements[rule] = [CHECKS[rule]]

    def capture(self, path, value, rules=(), *, effective=True):
        paths = []
        for loc, cell in S.leaves(path,value):
            if loc not in self.rows:
                self.rows[loc] = {'path':loc,'value':cell,'rule_ids':list(rules),'effective':effective,
                                  'disposition':'unverified','reason':'Source value retained for qualification.'}
            paths.append(loc)
        for rule in rules:
            self.check(rule)
        return paths

    def note(self, paths, rule, reason, *, disposition='unverified'):
        self.check(rule)
        for path in paths:
            row=self.rows[path]
            if rule not in row['rule_ids']:
                row['rule_ids'].append(rule)
            row.update(disposition=disposition,reason=reason)

    def emit(self, paths, rule, prop, value, scope='presentation'):
        if not paths:
            return
        self.note(paths,rule,'Mapped into presentation intent. Requires native encoding and observation.')
        self.operations.append({'rule_id':rule,'source_paths':paths,'property':prop,'value':value,
                                'scope':scope,'binding_id':self.binding})

    def handoff(self, paths, rule, reason, scope='semantic'):
        self.note(paths,rule,reason)
        self.handoffs.append({'rule_id':rule,'source_paths':paths,'scope':scope,
                              'reason':reason,'binding_id':self.binding})


def css(value):
    return isinstance(value,str) and re.fullmatch(r'#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?',value) is not None


def strings(value):
    return isinstance(value,list) and all(isinstance(x,str) for x in value)


def selected_layers(receipt, query, element, merge, prefix):
    """Retain competing original inputs. Per-field keyed maps inherit; ordered arrays replace."""
    cfg = S.resolved_config(query,element,merge)
    paths = {}
    conflicts = set()
    for layer, raw in S.layers(query,element,merge):
        base = prefix + '/' + layer + '/vis_config'
        if not isinstance(raw,dict) or not raw:
            receipt.capture(base, raw)
            continue
        for key,value in raw.items():
            loc=S.path_at(base,key)
            rows=receipt.capture(loc,value)
            previous=paths.setdefault(key,{})
            # A keyed override combines independent series options; arrays are whole ordered settings.
            current={p[len(loc):]:(p,receipt.rows[p]['value']) for p in rows}
            replace = not isinstance(value,dict) or not value
            for rel,(old,old_value) in list(previous.items()):
                overlaps = [r for r in current if r==rel or r.startswith(rel+'/') or rel.startswith(r+'/')]
                if replace or overlaps:
                    identical = rel in current and type(current[rel][1]) is type(old_value) and current[rel][1]==old_value
                    receipt.rows[old].update(effective=False,reason='Superseded source setting; retained as evidence.')
                    if not identical:
                        conflicts.add(key)
                    del previous[rel]
            previous.update(current)
    return cfg,{k:[p for p,_ in v.values()] for k,v in paths.items()},conflicts


def mapped_list(names, fields):
    if not strings(names) or any(n not in fields for n in names):
        return None
    return [fields[n]['target'] for n in names]


def plugin_registration(type_id, document, sha256, source_instance):
    # Resolve identity from the source registration. Never fetch or execute its entrypoint.
    if not isinstance(document,dict) or document.get('source_instance') != source_instance:
        raise ValueError('looker.visual.custom_visualization_source_instance_mismatch')
    origin = document.get('origin')
    entry = document.get('visualization')
    if origin not in ('looker_manifest','looker_admin') or not isinstance(entry,dict):
        raise ValueError('looker.visual.custom_visualization_registration_required')
    vid = entry.get('id')
    project = document.get('project')
    exact = isinstance(vid,str) and vid.strip() and (type_id==vid or
            isinstance(project,str) and project.strip() and type_id==project+'::'+vid)
    keys = ('url','file') if origin=='looker_manifest' else ('main',)
    if (not exact or sum(isinstance(entry.get(k),str) and bool(entry[k].strip()) for k in keys) != 1 or
            not isinstance(sha256,str) or not re.fullmatch('[0-9a-f]{64}',sha256)):
        raise ValueError('looker.visual.custom_visualization_registration_mismatch')
    return {'source_type':type_id,'registration_id':vid,'origin':origin,'registration_sha256':sha256}


def compile_component(out, query, meta, element, merge, prefix, registration=None):
    cfg,paths,conflicts=selected_layers(out,query,element,merge,prefix)
    fields=(meta or {}).get('fields',{})
    ctx=(meta or {}).get('presentation',{})
    raw_type=cfg.get('type',element.get('type'))
    plugin = registration(raw_type) if registration and isinstance(raw_type,str) else None
    if plugin:
        if 'type' in conflicts or not paths.get('type'):
            raise ValueError('looker.visual.ambiguous_custom_visualization_type')
        if raw_type.removeprefix('looker_') in {
                'bar','column','line','area','scatter','pie','donut','table','grid','single_value',
                'waterfall','combo','text','markdown','single_record','donut_multiples','funnel','timeline','map',
                'group','button','boxplot','google_map','static_map','geo_coordinates','geo_choropleth'}:
            raise ValueError('looker.visual.custom_registration_conflicts_with_builtin_type')
        out.emit(paths['type'],'CH-1','chart.custom_visualization',plugin)
        for key,source_paths in paths.items():
            if key!='type':
                out.note(source_paths,'QA-2','Check this registered visualization setting against the reviewed custom renderer.')
        return
    kind=raw_type.removeprefix('looker_') if isinstance(raw_type,str) else ''
    if kind in M.MAPS:
        source = paths.get('type') or out.capture('/element/type',raw_type)
        keys = {'type','hidden_fields','column_order',*M.MAP_COLOR_KEYS}
        out.emit(source,'CH-1','chart.type',kind)
        evidence = source + [p for k,items in paths.items() if k in keys-{'type'} for p in items]
        try:
            if keys & conflicts:
                raise ValueError('looker.parity.conflicting_map_settings')
            intent = M.map_intent(kind,query,cfg,fields)
        except ValueError as exc:
            out.handoff(evidence,'CH-1',str(exc))
            return
        out.emit(evidence,'CH-1','map.binding',intent)
        if intent['kind']=='region':
            out.handoff(source,'CH-1','Use a table for review until an observed native region map is qualified.',
                        scope='presentation')
        for key,items in paths.items():
            if key not in keys:
                out.note(items,'QA-2','Qualify this map option against the saved native example.',disposition='unsupported')
        return
    chart=kind in {'column','bar','line','area','scatter','pie','donut','waterfall','combo','gauge'}
    table=kind in {'grid','table'}
    kpi=kind=='single_value'
    category_axis='y' if kind=='bar' else 'x'
    value_axis='x' if kind=='bar' else 'y'
    if chart:
        out.check('CH-1')
        out.check('CH-11')
    if table or kpi:
        out.check('LY-3')
    if kpi:
        out.check('KP-4')
    if kind in ('pie','donut'):
        out.check('CH-13')
    def apply(key,rule,prop,value,scope='presentation'):
        src=paths.get(key,[])
        if key in conflicts:
            out.note(src,rule,'Conflicting source layers require evidence of effective display.')
        elif value is None:
            out.note(src,rule,'Source shape or target field mapping needs qualification.')
        else:
            out.emit(src,rule,prop,value,scope)
    handles=set()
    def handle(key,rule,prop,transform,scope='presentation'):
        if key in cfg:
            handles.add(key)
            apply(key,rule,prop,transform(cfg[key]),scope)
    boolean=lambda x:x if type(x) is bool else None
    text=lambda x:x if isinstance(x,str) else None
    if chart or table or kpi:
        rule = 'CH-1' if chart else 'TB-2' if table else 'KP-1'
        if 'type' in cfg:
            handle('type',rule,'chart.type',lambda _:kind)
        elif isinstance(element.get('type'),str):
            out.emit(out.capture('/element/type',element['type'],[rule]),rule,'chart.type',kind)
    def field_map(values,verify):
        if not isinstance(values,dict) or not all(k in fields and verify(v) for k,v in values.items()):
            return None
        return {fields[k]['target']:v for k,v in values.items()}
    handle('series_labels','FM-3','field.labels',lambda x:field_map(x,lambda v:isinstance(v,str)))
    if chart:
        handle('x_axis_label','CH-2',f'axis.{category_axis}.title',lambda x:'' if cfg.get('show_x_axis_label') is False else text(x))
        handle('show_x_axis_label','CH-2',f'axis.{category_axis}.title',lambda x:'' if x is False else text(cfg.get('x_axis_label')))
        handle('show_y_axis_labels','CH-2',f'axis.{value_axis}.title',lambda x:'' if x is False and 'y_axes' not in cfg else None)
        handle('show_x_axis_ticks','CH-2',f'axis.{category_axis}.labels_visible',boolean)
        handle('show_y_axis_ticks','CH-2',f'axis.{value_axis}.labels_visible',boolean)
        for name,axis in [('x',category_axis),('y',value_axis)]:
            handle(name+'_axis_gridlines','CH-7',f'axis.{axis}.grid',boolean)
        handle('stacking','CH-5','chart.stacking',lambda x:{'normal':'stack','stacked':'stack','percent':'stack_percentage','grouped':'group','overlay':'overlay'}.get(x) if isinstance(x,str) else None)
        handle('hidden_fields','CH-6','series.hidden',lambda x:mapped_list(x,fields))
        handle('show_totals_labels','CH-10','chart.stack_total_labels',boolean)
        handle('show_value_labels','CH-1','series.labels_visible',boolean)
        source_scale=cfg.get('x_axis_scale')
        proven_auto=ctx.get('observed_date_scale') if ctx.get('source_render_reference') else None
        continuous=source_scale=='time' or (source_scale=='auto' and proven_auto=='temporal')
        date_field=fields.get(ctx.get('category_field'),{}).get('type') in ('date','timestamp')
        band=source_scale=='ordinal' or (source_scale=='auto' and proven_auto=='nominal') or (not date_field and source_scale!='time')
        if 'x_axis_datetime_label' in cfg:
            handle('x_axis_datetime_label','FM-2',f'axis.{category_axis}.date_format',lambda x:text(x) if continuous else None)
            if source_scale=='ordinal':
                for path in paths['x_axis_datetime_label']:
                    out.rows[path].update(effective=False,reason='Looker applies this axis-format override only to a time scale.')
        def color_map(values):
            known=set(ctx.get('pivot_values',[]))
            if not isinstance(values,dict) or not all((n in fields or n in known) and css(v) for n,v in values.items()):
                return None
            return {fields[n]['target'] if n in fields else n:v for n,v in values.items()}
        handle('series_colors','CH-12','series.colors',color_map)
        handle('column_spacing_ratio','CH-8','chart.band_spacing',lambda x:x if type(x) in (int,float) and 0<=x<=1 and band else None)
        handle('column_group_spacing_ratio','CH-8','chart.series_spacing',lambda x:x if type(x) in (int,float) and 0<=x<=1 and band else None)
        handle('series_spacing_ratio','CH-8','chart.series_spacing',lambda x:x if type(x) in (int,float) and 0<=x<=1 else None)
        handle('hide_legend','CH-9','chart.legend_visible',lambda x:not x if type(x) is bool else None)
        handle('show_legend','CH-9','chart.legend_visible',boolean)
        legend = ('legend_title','show_legend_title','hide_legend','show_legend')
        if 'legend_title' in cfg or 'show_legend_title' in cfg or 'observed_legend_title' in ctx:
            handles.update(legend[:2])
            refs = [p for k in legend[:2] for p in paths.get(k,())]
            title = cfg.get('legend_title', ctx.get('observed_legend_title'))
            if 'legend_title' not in cfg and 'observed_legend_title' in ctx:
                refs += out.capture(prefix+'/observed_legend_title',title,['CH-15'])
            if (conflicts.intersection(legend) or
                    any(type(cfg[k]) is not bool for k in legend[1:] if k in cfg) or
                    ('show_legend' in cfg and 'hide_legend' in cfg and cfg['show_legend']==cfg['hide_legend'])):
                out.handoff(refs,'CH-15','Resolve conflicting legend visibility or title settings.','presentation')
            elif cfg.get('hide_legend') or cfg.get('show_legend') is False:
                out.note(refs,'CH-15','Title suppressed by the hidden legend.',disposition='honored')
                for ref in refs:
                    out.rows[ref]['effective']=False
            elif cfg.get('show_legend_title') is False or isinstance(title,str):
                out.emit(refs,'CH-15','chart.legend_title','' if cfg.get('show_legend_title') is False else title)
            else:
                out.handoff(refs,'CH-15','Obtain the displayed title from the source example.','presentation')
        if kind in ('pie','donut'):
            handle('inner_radius','CH-13','chart.inner_radius',lambda x:x if type(x) in (int,float) and 0<=x<=100 else None)
        if 'hidden_pivots' in cfg:
            handles.add('hidden_pivots')
            out.handoff(paths['hidden_pivots'],'CH-6','Map hidden pivot by identity; prove reorder and new-value behavior before introducing a calculation.')
        handle('colors','CH-12','chart.palette',lambda x:x if isinstance(x,list) and all(css(v) for v in x) else None)
        if 'color_application' in cfg:
            handles.add('color_application')
            spec=cfg['color_application']
            catalog=(meta or {}).get('palette_catalog',{})
            palette=None
            if isinstance(spec,dict):
                pid=spec.get('palette_id') or (spec['palette'].get('id') if isinstance(spec.get('palette'),dict) else None) or spec.get('collection_id')
                if isinstance(pid,str):
                    palette=catalog.get(pid)
            apply('color_application','CH-12','chart.palette',palette if isinstance(palette,list) and all(css(v) for v in palette) else None)
        if 'x_axis_scale' in cfg:
            handles.add('x_axis_scale')
            field=ctx.get('category_field')
            scale=cfg['x_axis_scale']
            mode={'ordinal':'nominal','time':'temporal'}.get(scale) if isinstance(scale,str) else None
            if scale=='auto':
                mode=ctx.get('observed_date_scale') if ctx.get('source_render_reference') else None
            value=None
            if mode in ('nominal','temporal') and field in fields and fields[field]['type'] in ('date','timestamp'):
                value={'scale':mode,'source_scale':scale,'field':fields[field]['target'],'date_only':fields[field]['type']=='date'}
            apply('x_axis_scale','CH-4',f'axis.{category_axis}.date_mode',value)
        if 'colors' not in cfg and 'color_application' not in cfg and 'default_palette' in ctx:
            palette=ctx['default_palette']
            sp=out.capture(prefix+'/metadata/default_palette',palette,['CH-12'])
            if isinstance(palette,list) and palette and all(css(c) for c in palette):
                out.emit(sp,'CH-12','chart.palette',palette)
        if kind in ('bar','column'):
            out.check('CH-8')
            if kind=='bar':
                out.check('CH-3')
        if 'y_axes' in cfg and isinstance(cfg['y_axes'],list):
            handles.add('y_axes')
            # Axis assignment and title operate together. Never flatten a secondary axis onto the primary.
            axes=[]
            for axis in cfg['y_axes']:
                if not isinstance(axis,dict):
                    break
                names=axis.get('series',[])
                if not isinstance(names,list) or any(not isinstance(v,dict) or not isinstance(v.get('id'),str) or v['id'] not in fields for v in names):
                    break
                side=axis.get('orientation')
                if side not in ('left','right','top','bottom') or not set(axis)<={'label','showLabels','orientation','series'}:
                    break
                axes.append({'side':side,'title':axis.get('label'),'show_labels':axis.get('showLabels'),
                             'series':[fields[v['id']]['target'] for v in names]})
            apply('y_axes','CH-2','series.axes',axes if len(axes)==len(cfg['y_axes']) else None)
        if ctx.get('source_result_order') and isinstance(ctx.get('source_result_order'),list) and 'stacking' in paths:
            order=ctx['source_result_order']
            if isinstance(cfg.get('hidden_fields',[]),list) and all(isinstance(v,str) for v in order):
                visible=[x for x in order if x not in cfg.get('hidden_fields',[])]
                mapped=mapped_list(visible,fields)
                if mapped is not None:
                    apply('stacking','CH-5','series.order',mapped)
        if isinstance(query.get('sorts'),list) and query['sorts']:
            sp=out.capture(prefix+'/query/sorts',query['sorts'],['CH-3'])
            sort=query['sorts'][0]
            cat=ctx.get('category_field')
            if isinstance(sort,str) and cat in fields and fields[cat]['type']=='string':
                match=re.fullmatch(r'([^\s]+)(?: (asc|desc))?',sort)
                if match and match[1] in fields and (kind=='bar' or cat!=match[1]):
                    out.emit(sp,'CH-3',f'axis.{category_axis}.sort',{'field':fields[match[1]]['target'],
                             'order':'descending' if match[2]=='desc' else 'ascending'})
        if query.get('total') is True:
            sp=out.capture(prefix+'/query/total',True,['CH-11'])
            out.handoff(sp,'CH-11','Exclude totals before chart/window calculations. Verify denominator before changing any saved query.')
    if table:
        handle('series_text_format','TB-5','table.text_formats',lambda x:field_map(x,lambda v:isinstance(v,dict)))
        handle('truncate_text','TB-5','table.truncate_text',boolean)
        handle('column_order','TB-2','table.column_order',lambda x:mapped_list(x,fields))
        handle('hidden_fields','TB-1','table.hidden_fields',lambda x:mapped_list(x,fields))
        handle('transpose','TB-3','table.transpose',boolean)
        handle('show_totals','TB-6','table.totals_visible',lambda v:False if cfg.get('hide_totals') is True else boolean(v))
        handle('hide_totals','TB-6','table.totals_visible',lambda v:not v and cfg.get('show_totals',True) if type(v) is bool else None)
        handle('size_to_fit','TB-7','table.size_to_fit',boolean)
        handle('header_text_alignment','TB-5','table.header_alignment',lambda x:x if x in ('left','center','right') else None)
        if 'conditional_formatting' in cfg:
            handles.add('conditional_formatting')
            rows=cfg['conditional_formatting']
            translated=[]
            if isinstance(rows,list):
                for row in rows:
                    if not isinstance(row,dict):
                        break
                    names=row.get('fields',[k for k,f in fields.items() if f['type']=='number'])
                    mapped=mapped_list(names,fields)
                    if mapped is None: break
                    translated.append({**row,'fields':mapped})
            apply('conditional_formatting','TB-4','table.conditional_formatting',translated if isinstance(rows,list) and len(translated)==len(rows) else None)
        if 'series_cell_visualizations' in cfg:
            handles.add('series_cell_visualizations')
            if kind=='table':
                out.note(paths['series_cell_visualizations'],'TB-8','The legacy table ignores cell bars; retain the source appearance.',disposition='honored')
            else:
                apply('series_cell_visualizations','TB-8','table.cell_bars',field_map(cfg['series_cell_visualizations'],lambda v:isinstance(v,dict)))
        if 'sorts' in query:
            sp=out.capture(prefix+'/query/sorts',query['sorts'],['TB-2'])
            out.note(sp,'TB-2','Keep the saved query sort and compare first rows, including calculated fields.')
    if kpi:
        handle('single_value_title','KP-1','kpi.title',text)
        if 'single_value_title' in cfg and cfg['single_value_title'] and 'single_value_title' not in conflicts:
            out.emit(paths['single_value_title'],'KP-1','tile.title_visible',False,'container')
        handle('custom_color','KP-3','kpi.color',lambda x:x if css(x) else None)
        handle('conditional_formatting','KP-3','kpi.conditional_colors',lambda x:x if isinstance(x,list) and all(isinstance(r,dict) for r in x) else None)
        handle('font_size','KP-4','kpi.source_font_size',lambda x:x if type(x) in (int,float) and x>0 else None)
        if cfg.get('show_comparison') is False and 'show_comparison' not in conflicts:
            handles.update({'comparison_type','show_comparison'})
            out.note(paths['show_comparison']+paths.get('comparison_type',[]),'KP-2',
                     'The source explicitly hides its comparison.',disposition='honored')
        else:
            handle('comparison_type','KP-2','kpi.comparison',lambda x:x if x in ('value','progress','progress_percentage') else None)
    handle('value_format','FM-1','tile.number_format',text)
    handle('value_format_name','FM-1','tile.named_number_format',text)
    handle('series_value_format','FM-1','field.number_formats',lambda x:field_map(x,lambda v:isinstance(v,str)))
    handle('date_format','FM-2','tile.date_format',text)
    handle('show_view_names','FM-3','field.show_view_names',boolean)
    special={
        'hidden_pivots':'CH-6','series_order':'CH-5','column_spacing_ratio':'CH-8','series_spacing_ratio':'CH-8',
        'legend_position':'CH-9','hide_legend':'CH-9','show_legend':'CH-9','inner_radius':'CH-13',
        'series_text_format':'TB-5','truncate_column_names':'TB-5','truncate_text':'TB-5','series_column_widths':'TB-7',
        'conditional_formatting':'KP-3' if kpi else 'TB-4','enable_conditional_formatting':'KP-3' if kpi else 'TB-4',
        'series_value_format':'FM-1','value_format':'FM-1','value_format_name':'FM-1',
        'date_format':'FM-2','label_value_format':'FM-1','show_view_names':'FM-3',
        'show_comparison':'KP-2','comparison_label':'KP-2','show_comparison_label':'KP-2',
        'font_size':'KP-4','show_single_value_title':'KP-1','show_y_axis_label':'CH-2',
    }
    for key,rule in special.items():
        if key in cfg and key not in handles:
            handles.add(key)
            if key in ('hidden_pivots','series_order'):
                out.handoff(paths[key],rule,'Bind source pivot values by identity; verify reordered and new categories before applying.')
            else:
                apply(key,rule,'source.'+key,None)
    for key in paths.keys()-handles:
        out.note(paths[key],'QA-2','No qualified rule for this source setting.',disposition='unsupported')
    for key,rule in [('value_format','FM-1'),('value_format_name','FM-1'),('date_format','FM-2'),('html','TX-5'),('label','FM-3')]:
        for field,options in ctx.get('field_settings',{}).items():
            if not isinstance(options,dict) or key not in options:
                continue
            base=S.path_at(prefix+'/metadata/field_settings',field)
            sp=out.capture(S.path_at(base,key),options[key],[rule])
            if key=='html' and field in fields:
                style=T.field_style(options[key])
                if style:
                    prop,value=style
                    out.emit(sp,rule,prop,{fields[field]['target']:value})
                else:
                    out.handoff(sp,rule,'Field-level HTML needs a reviewed inert equivalent.','presentation')
                continue
            override={'label':'series_labels','value_format':'series_value_format'}.get(key)
            if override and isinstance(cfg.get(override),dict) and field in cfg[override]:
                for path in sp:
                    out.rows[path].update(effective=False,reason='The display setting on this tile overrides the default for this field.')
                continue
            if field in fields and key in ('value_format','date_format','label') and isinstance(options[key],str):
                prop={'value_format':'field.number_formats','date_format':'field.date_formats','label':'field.labels'}[key]
                out.emit(sp,rule,prop,{fields[field]['target']:options[key]})
            else:
                out.handoff(sp,rule,'Qualify field-specific source formatting or HTML before translating.','presentation')


def placements(dashboard, element_id):
    result = []
    for i,layout in enumerate(dashboard.get('dashboard_layouts') or []):
        lid=str(layout.get('id') or f'layout-index-{i}')
        for j,item in enumerate(layout.get('dashboard_layout_components') or []):
            if item.get('dashboard_element_id')!=element_id:
                continue
            result.append({'placement_id':str(item.get('id') or f'component-index-{j}'),
                           'layout_id':lid,'element_id':element_id,
                           'tab_id':item.get('dashboard_tab_id',layout.get('dashboard_tab_id')),'layout':item})
    if len({(p['layout_id'],p['placement_id']) for p in result})!=len(result):
        raise ValueError('looker.parity.ambiguous_source_placement')
    return result


def check_context(context):
    if not isinstance(context,dict) or set(context)-{'field_settings','category_field','source_result_order',
        'observed_date_scale','source_render_reference','pivot_values','default_palette','observed_legend_title'}:
        raise ValueError('looker.parity.invalid_presentation_metadata')
    if 'observed_legend_title' in context and not (isinstance(context['observed_legend_title'],str)
            and isinstance(context.get('source_render_reference'),str) and context['source_render_reference'].strip()):
        raise ValueError('looker.parity.legend_observation_required')
    extra=context.get('field_settings',{})
    if not isinstance(extra,dict) or not all(isinstance(v,dict) for v in extra.values()):
        raise ValueError('looker.parity.invalid_presentation_field_settings')
    if 'pivot_values' in context and not strings(context['pivot_values']):
        raise ValueError('looker.parity.invalid_source_pivot_values')
    if 'source_result_order' in context and not strings(context['source_result_order']):
        raise ValueError('looker.parity.invalid_source_result_order')
    if 'category_field' in context and not isinstance(context['category_field'],str):
        raise ValueError('looker.parity.invalid_category_field')


def _note(out, element):
    if not any(element.get(k) for k in ('note_text','note_text_as_html','note')):
        return
    nested = element.get('note') or {}
    if type(nested) is not dict:
        out.handoff(out.capture('/element/note_present',True),'TX-6','Inspect the source note shape.','content')
        return
    attrs = {k:element['note_'+k] for k in ('text','display','state','visible','hidden')
             if 'note_'+k in element}
    values = {**nested, **attrs}
    refs = out.capture('/element/note_present', True, ['TX-6'])
    display, state = values.get('display'), values.get('state')
    # Never promote hidden or conflicting text into the presentation or the handoff.
    if any(nested[k] != attrs[k] for k in nested.keys() & attrs.keys()):
        out.handoff(refs,'TX-6','Resolve conflicting source note settings.','content')
        return
    if values.get('hidden') is True or values.get('visible') is False or display in ('hidden','none') or state=='hidden':
        out.note(refs,'TX-6','Keep the note hidden.',disposition='honored')
        return
    if (set(values)-{'text','display','state','visible','hidden'}
            or any(type(values[k]) is not bool for k in ('hidden','visible') if k in values)
            or display not in ('above','below','hover') or state not in (None,'expanded','collapsed')):
        out.handoff(refs,'TX-6','Verify note visibility and placement from the source.','content')
        return
    refs += out.capture('/element/note_display',display,['TX-6'])
    if state is not None:
        refs += out.capture('/element/note_state',state,['TX-6'])
    raw = values.get('text')
    if isinstance(raw,str) and not raw.strip():
        out.note(refs,'TX-6','No visible note content.',disposition='honored')
        return
    if (not isinstance(raw,str) or len(raw)>32768 or re.search(r'[<>\x00-\x08\x0b\x0c\x0e-\x1f]|\{\{|\{%|://|(?:javascript|data|vbscript)\s*:',raw,re.I)):
        out.handoff(refs,'TX-6','Review the note for a safe plain-text representation.','content')
        return
    refs += out.capture('/element/note_text',raw,['TX-6'])
    out.check('TX-4')
    out.emit(refs,'TX-6','tile.note',dict(text=T.escaped(raw.replace('\r\n','\n').replace('\r','\n')),
                                         display=display,state=state),'container')


def presentation(dash, element, components, *, merge=None, merged=False, source_instance='', approved_images=(), listeners=None, registration=None):
    out=Receipt()
    eid=element['id']
    pp=placements(dash,eid)
    if pp:
        out.check('LY-3')
    for binding,query,meta in components:
        out.binding=binding
        check_context((meta or {}).get('presentation',{}))
        compile_component(out,query or {},meta,element,merge,S.path_at('/components',binding),registration)
    out.binding=None
    if not components:
        compile_component(out,{},None,element,merge,'/content',registration)
        if isinstance(element.get('type'),str):
            kind = element['type']
            source = out.capture('/element/type',kind)
            if kind in ('text','text_tile','rich_text','markdown','note','image','button'):
                out.note(source,'TX-3','The source identifies an inline content tile. Verify its native placement and content.',
                         disposition='honored')
    if merged:
        sp=out.capture('/merge/definition',merge if merge is not None else {},['LY-2'])
        out.handoff(sp,'LY-2','Keep one displayed result. Bind primary query, join keys, grain and unmatched rows; verify totals and restricted-user behavior.')
    if 'title_hidden' in element:
        sp=out.capture('/element/title_hidden',element['title_hidden'],['LY-1'])
        if type(element['title_hidden']) is bool:
            out.emit(sp,'LY-1','tile.title_visible',not element['title_hidden'],'container')
    for p in pp:
        if 'title_hidden' in p['layout']:
            base=S.path_at(S.path_at('/placements',p['layout_id']),p['placement_id'])
            sp=out.capture(base+'/title_hidden',p['layout']['title_hidden'],['LY-1'])
            if type(p['layout']['title_hidden']) is bool:
                out.emit(sp,'LY-1','tile.title_visible',not p['layout']['title_hidden'],'container')
                out.operations[-1].update(placement_id=p['placement_id'],layout_id=p['layout_id'])
    _note(out,element)
    text_keys=('rich_content_json','rich_content','body_text','body_text_as_html','text')
    supplied=[key for key in text_keys if key in element and element[key] is not None]
    if supplied:
        out.check('LY-3')
        out.check('TX-4')
        is_slate=any(k in supplied for k in ('rich_content_json','rich_content'))
        if 'title_text' in element:
            sp=out.capture('/element/title_text',element['title_text'],['TX-1'])
            if is_slate:
                out.emit(sp,'TX-1','tile.title_visible',False,'container')
        for i,key in enumerate(supplied):
            sp=out.capture('/element/'+key,element[key],['TX-3'],effective=i==0)
            if i:
                out.note(sp,'TX-3','Alternate captured representation retained for comparison.')
                continue
            kind='slate' if key.startswith('rich_content') else 'markdown'
            value,gaps=T.translate(element[key],kind=kind,approved=approved_images,source_host=urlsplit(source_instance).hostname)
            if value is not None and not gaps:
                out.emit(sp,'TX-3','text.markdown',value,'container')
            else:
                out.handoff(sp,'TX-3',' '.join(gaps),'content')
            if any('image' in str(out.rows[p]['value']).lower() or '![' in str(out.rows[p]['value']) or '<img' in str(out.rows[p]['value']) for p in sp):
                out.note(sp,'TX-2','Verify image provenance, availability and load in native view.')
    for i,control in enumerate(dash.get('dashboard_filters') or []):
        if not isinstance(control,dict):
            continue
        base=f'/dashboard_filters/{i}'
        if 'listens_to_filters' in control:
            sp=out.capture(base+'/listens_to_filters',control['listens_to_filters'],['FL-1'])
            if strings(control['listens_to_filters']) and control.get('name'):
                out.emit(sp,'FL-1','control.suggestion_parents',{'child':control['name'],'parents':control['listens_to_filters']},'interaction')
        if control.get('default_value')=='-NULL':
            sp=out.capture(base+'/default_value','-NULL',['FL-3'])
            out.handoff(sp,'FL-3','Qualify not-null for the selected control path; compare source and target under effective access.')
        for binding,q,_ in components:
            q=q or {}
            if not isinstance(q.get('filters'),dict):
                continue
            listener=listeners(element,q) if listeners else element.get('listen')
            field=listener.get(control.get('name')) if isinstance(listener,dict) else None
            if control.get('default_value') in (None,'',[]) and field and field in q['filters']:
                out.binding=binding
                sp=out.capture(S.path_at(S.path_at('/components',binding)+'/query/filters',field),q['filters'][field],['FL-2'])
                if 'default_value' in control:
                    sp += out.capture(base+'/default_value',control['default_value'],['FL-2'])
                out.handoff(sp,'FL-2','Preserve the fixed predicate on initial and cleared states and apply a selected control according to the source listener.')
    for binding,q,_ in components:
        q=q or {}
        out.binding=binding
        for field,v in (q.get('filters') or {}).items():
            if v=='-NULL':
                base=S.path_at('/components',binding)+'/query/filters'
                sp=out.capture(S.path_at(base,field),v,['FL-3'])
                out.handoff(sp,'FL-3','Qualify native typed not-null on the actual query path. Otherwise reuse/request a reviewed Topic field and compare nulls, zero and empty strings.')
    return {'schema_version':'looker-visual-presentation.v1','element_id':eid,'placements':pp,
            'settings':list(out.rows.values()),'operations':out.operations,'requirements':out.requirements,
            'handoffs':out.handoffs,'rendered_parity_verified':False}
