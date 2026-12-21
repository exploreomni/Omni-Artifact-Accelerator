"""Offline source-to-presentation regression cases. All captures and labels are synthetic."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'skills/omni-artifact-translator/scripts/looker_parity.py'
spec=importlib.util.spec_from_file_location('looker_visual_parity_test',SCRIPT)
A=importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
V=A.V
FIELD={'day':('d.day','date'),'label':('d.label','string'),'count':('d.units','number'),'target':('d.target','number')}
META={'fields':{s:{'target':t,'label':s.title(),'type':k} for s,(t,k) in FIELD.items()},
      'reference':'fixture metadata','palette_catalog':{'warm':['#dd5533','#ddaa33']}}
DASH={'id':'db','dashboard_layouts':[{'id':'desk','dashboard_layout_components':[
          {'id':'loc','dashboard_element_id':'tile','width':8,'height':6}]}]}


def compile_tile(config, *, query=None, element=None, context=None, dashboard=None, **extra):
    source={'id':'tile','type':'vis',**(element or {})}
    q={'id':'q','fields':list(FIELD),'vis_config':config,**(query or {})}
    meta=copy.deepcopy(META)
    if context is not None:
        meta['presentation']=context
    return V.presentation(dashboard or DASH,source,[('bound',q,meta)],**extra)


def property_values(report, name):
    return [op['value'] for op in report['operations'] if op['property']==name]


def reviewed(report, rule, key):
    return any(row['effective'] and rule in row['rule_ids'] and row['disposition']=='unverified'
               and key in row['path'] for row in report['settings'])


class ChartRules(unittest.TestCase):
    def test_native_legend_titles_explicit_hidden_blank_and_observed(self):
        chart = {'type':'looker_column'}
        for title in ('Revenue',''):
            result = compile_tile(dict(chart,legend_title=title))
            self.assertEqual(property_values(result,'chart.legend_title'),[title])
        result = compile_tile(dict(chart,legend_title='Fee',show_legend_title=False))
        self.assertEqual(property_values(result,'chart.legend_title'),[''])
        self.assertEqual(property_values(compile_tile(chart),'chart.legend_title'),[])
        self.assertEqual(property_values(compile_tile(dict(chart,legend_title='Fee',hide_legend=True)),
                                         'chart.legend_title'),[])
        self.assertEqual(property_values(compile_tile(chart,context=dict(observed_legend_title='Year',
                          source_render_reference='verified source')),'chart.legend_title'),['Year'])
        with self.assertRaisesRegex(ValueError,'observation_required'):
            compile_tile(chart,context=dict(observed_legend_title='Year'))

    def test_note_placement_visibility_and_markup(self):
        def result(**attrs):
            return compile_tile({'type':'looker_column'},element=attrs)
        for location in ('above','below','hover'):
            content = ('Daily\n'+'a'*3000)
            r = result(note_text=content,note_text_as_html='<p>Alternate</p>',note_display=location,
                       note_state='expanded')
            self.assertEqual(property_values(r,'tile.note'),[dict(display=location,state='expanded',text=content)])
        for value in ('','   ','<script>bad</script>','{{ query }}','[link](javascript:run)'):
            self.assertEqual(property_values(result(note_text=value,note_display='above'),'tile.note'),[])
        for attrs in (dict(note_visible=False),dict(note_state='hidden'),dict(note_hidden=True)):
            r = result(note_text='HIDDEN',note_display='below',**attrs)
            self.assertNotIn('HIDDEN',str(r))
        self.assertTrue(result(note_text='unknown')['handoffs'])

    def test_shape_axis_assignment_sort_grids_and_labels(self):
        # CH-1, CH-2, CH-3, CH-7. A horizontal bar uses a physical y category axis.
        r=compile_tile({'type':'looker_bar','x_axis_label':'Site','x_axis_gridlines':False,'y_axis_gridlines':True,
                        'show_value_labels':True,'y_axes':[{'label':'Units','orientation':'bottom','showLabels':True,
                                                       'series':[{'id':'count'}]}]},
                       context={'category_field':'label'},query={'sorts':['count desc']})
        self.assertEqual(property_values(r,'chart.type'),['bar'])
        self.assertEqual(property_values(r,'series.labels_visible'),[True])
        self.assertEqual(property_values(r,'axis.y.title'),['Site'])
        self.assertEqual(property_values(r,'series.axes')[0][0]['series'],['d.units'])
        self.assertEqual(property_values(r,'axis.y.sort'),[{'field':'d.units','order':'descending'}])
        self.assertEqual(property_values(r,'axis.y.grid'),[False])
        self.assertEqual(property_values(r,'axis.x.grid'),[True])
        hidden=compile_tile({'type':'looker_line','show_x_axis_label':False})
        self.assertEqual(property_values(hidden,'axis.x.title'),[''])

    def test_source_plugin_registration_matches_identity_instance_and_selected_layer(self):
        pin='6'*64
        doc={'origin':'looker_admin','source_instance':'site','visualization':{'id':'bands','main':'bands.js'}}
        def registered(key):
            return V.plugin_registration(key,doc,pin,'site')
        r=compile_tile({'type':'bands','band_width':3},registration=registered)
        plugin=property_values(r,'chart.custom_visualization')[0]
        self.assertEqual((plugin['origin'],plugin['source_type'],plugin['registration_sha256']),('looker_admin','bands',pin))
        self.assertIn('band_width',r['settings'][1]['path'])
        with self.assertRaisesRegex(ValueError,'source_instance_mismatch'):
            V.plugin_registration('bands',{**doc,'source_instance':'different'},pin,'site')
        with self.assertRaisesRegex(ValueError,'registration_mismatch'):
            registered('unknown')
        with self.assertRaisesRegex(ValueError,'registration_mismatch'):
            V.plugin_registration('bands',{**doc,'origin':'looker_manifest','visualization':{
                'id':'bands','url':'registered.js','file':'local.js'}},pin,'site')
        with self.assertRaisesRegex(ValueError,'ambiguous_custom_visualization_type'):
            compile_tile({'type':'looker_bar'},element={'vis_config':{'type':'bands'}},registration=registered)
        with self.assertRaisesRegex(ValueError,'conflicts_with_builtin'):
            compile_tile({'type':'looker_bar'},registration=lambda key:V.plugin_registration(key,{
                **doc,'visualization':{'id':key,'main':'bar.js'}},pin,'site'))

    def test_element_visual_type_fallback_and_hidden_comparison(self):
        receipt = compile_tile({'show_comparison':False,'comparison_type':'progress'},element={'type':'single_value'})
        self.assertEqual(property_values(receipt,'chart.type'),['single_value'])
        self.assertEqual(property_values(receipt,'kpi.comparison'),[])
        self.assertIn('/element/type',next(op['source_paths'] for op in receipt['operations'] if op['property']=='chart.type'))
        self.assertEqual(property_values(compile_tile({}, element={'type':'vis'}),'chart.type'),[])

    def test_date_grain_band_spacing_and_override(self):
        # CH-4, CH-8, FM-2. Preserve calendar date vs real timestamp semantics, hold unknown auto.
        for mode,expected in [('ordinal','nominal'),('time','temporal'),('auto',None)]:
            r=compile_tile({'type':'looker_column','x_axis_scale':mode,'column_spacing_ratio':.25,
                            'x_axis_datetime_label':'%b %e'},context={'category_field':'day'})
            self.assertEqual([v['scale'] for v in property_values(r,'axis.x.date_mode')],[expected] if expected else [])
            self.assertTrue(all(v['date_only'] for v in property_values(r,'axis.x.date_mode')))
            self.assertEqual(property_values(r,'axis.x.date_format'),['%b %e'] if mode=='time' else [])
            self.assertEqual(property_values(r,'chart.band_spacing'),[.25] if mode=='ordinal' else [])
        r=compile_tile({'type':'looker_column','x_axis_scale':'auto'},context={'category_field':'day',
                       'observed_date_scale':'nominal','source_render_reference':'pinned source axis'})
        self.assertEqual(property_values(r,'axis.x.date_mode')[0]['scale'],'nominal')

    def test_stack_hidden_totals_order_palette_and_stable_pivot_color(self):
        # CH-5, CH-6, CH-10, CH-11, CH-12. A chart total would double the source denominator.
        context={'source_result_order':['target','count'],'pivot_values':['Queued','Done']}
        config={'type':'looker_column','stacking':'normal','hidden_fields':['target'],
                'hidden_pivots':{'Queued':['count']},'show_totals_labels':True,
                'series_colors':{'Queued':'#ef2323','count':'#002233'},'color_application':{'palette_id':'warm'}}
        r=compile_tile(config,query={'total':True},context=context)
        self.assertEqual(property_values(r,'series.order'),[['d.units']])
        self.assertEqual(property_values(r,'series.hidden'),[['d.target']])
        self.assertEqual(property_values(r,'chart.stack_total_labels'),[True])
        self.assertEqual(property_values(r,'series.colors'),[{'Queued':'#ef2323','d.units':'#002233'}])
        self.assertEqual(property_values(r,'chart.palette'),[META['palette_catalog']['warm']])
        reordered=compile_tile(config,context={**context,'pivot_values':['Done','Queued','New']})
        self.assertEqual(property_values(r,'series.colors'),property_values(reordered,'series.colors'))
        self.assertEqual({h['rule_id'] for h in r['handoffs']},{'CH-6','CH-11'})
        self.assertFalse(any(op['property'].startswith('query.') for op in r['operations']))

    def test_legend_and_pie_preserve_native_qualification_boundary(self):
        # CH-9, CH-13. Seeing a legend is different from observing a series toggle.
        r=compile_tile({'type':'looker_pie','hide_legend':False,'inner_radius':0})
        self.assertEqual(property_values(r,'chart.legend_visible'),[True])
        self.assertEqual(property_values(r,'chart.inner_radius'),[0])
        self.assertIn('Toggle',r['requirements']['CH-9'][0])
        self.assertFalse(r['rendered_parity_verified'])


class TableAndKpiRules(unittest.TestCase):
    def test_merged_table_hidden_fields_order_sorts_transpose_and_rules(self):
        # TB-1–4, LY-2. Omitted field scopes target numeric columns; empty lists apply nowhere.
        cfg={'type':'looker_grid','hidden_fields':['target'],'column_order':['label','count','target'],
             'transpose':True,'conditional_formatting':[{'type':'greater than','value':10},
                    {'type':'between','fields':[],'value':1},{'type':'along a scale','fields':['count'],
                    'colors':['#000000','#ffffff'],'midpoint':5,'mirror':True}]}
        q={'sorts':['running_calc desc']}
        r=compile_tile(cfg,query=q,merged=True,merge={'source_queries':[{'query_id':'q'}],'vis_config':{}})
        self.assertEqual(property_values(r,'table.hidden_fields'),[['d.target']])
        self.assertEqual(property_values(r,'table.column_order'),[['d.label','d.units','d.target']])
        self.assertEqual(property_values(r,'table.transpose'),[True])
        rows=property_values(r,'table.conditional_formatting')[0]
        self.assertEqual([row['fields'] for row in rows],[['d.units','d.target'],[],['d.units']])
        self.assertTrue(rows[2]['mirror'])
        self.assertTrue(reviewed(r,'TB-2','/query/sorts'))
        self.assertIn('LY-2',{h['rule_id'] for h in r['handoffs']})

    def test_align_totals_stretch_and_legacy_cell_bars(self):
        # TB-5–8.
        options={'header_text_alignment':'center','series_text_format':{'label':{'bold':True,'align':'left'}},
                 'show_totals':True,'hide_totals':True,'size_to_fit':True,
                 'series_cell_visualizations':{'count':{'is_active':True,'color':'#223344'}}}
        r=compile_tile({'type':'looker_grid',**options})
        self.assertEqual(property_values(r,'table.header_alignment'),['center'])
        self.assertEqual(property_values(r,'table.text_formats')[0]['d.label']['bold'],True)
        self.assertEqual(set(property_values(r,'table.totals_visible')),{False})
        self.assertEqual(property_values(r,'table.size_to_fit'),[True])
        self.assertEqual(property_values(r,'table.cell_bars')[0]['d.units']['color'],'#223344')
        legacy=compile_tile({'type':'table',**options})
        self.assertEqual(property_values(legacy,'table.cell_bars'),[])

    def test_kpi_title_progress_conditional_color_and_fit(self):
        # KP-1–4. No source target value is invented for progress.
        options={'type':'single_value','single_value_title':'Units shipped','comparison_type':'progress_percentage',
                 'conditional_formatting':[{'type':'less than','value':0,'color':'#ed3411'}],'font_size':22}
        r=compile_tile(options)
        self.assertEqual(property_values(r,'kpi.title'),['Units shipped'])
        self.assertEqual(property_values(r,'tile.title_visible'),[False])
        self.assertEqual(property_values(r,'kpi.comparison'),['progress_percentage'])
        self.assertEqual(property_values(r,'kpi.conditional_colors')[0][0]['value'],0)
        self.assertEqual(property_values(r,'kpi.source_font_size'),[22])
        self.assertIn('narrow',r['requirements']['KP-4'][0])

    def test_field_formats_visible_labels_and_html_semantic_review(self):
        # FM-1–3, TX-5. Display overrides preserve field identities, values and source examples.
        r=compile_tile({'type':'looker_grid','series_value_format':{'count':'$#,##0.00'},
                       'series_labels':{'count':'Packages'},'value_format_name':'usd'},
                       context={'field_settings':{'day':{'date_format':'%Y-%m-%d'},
                      'target':{'html':'<custom-gauge>value</custom-gauge>'}}})
        self.assertEqual(property_values(r,'field.number_formats'),[{'d.units':'$#,##0.00'}])
        self.assertEqual(property_values(r,'tile.named_number_format'),['usd'])
        self.assertEqual(property_values(r,'field.labels'),[{'d.units':'Packages'}])
        self.assertEqual(property_values(r,'field.date_formats'),[{'d.day':'%Y-%m-%d'}])
        self.assertIn('TX-5',{h['rule_id'] for h in r['handoffs']})
        self.assertFalse(any('custom-gauge' in str(op) for op in r['operations']))


class ContentAndWorkflowRules(unittest.TestCase):
    def test_slate_html_images_semantic_headings_and_code(self):
        # TX-1–4. Suppressing an internal title never strips a real visible heading.
        url='https://media.example.invalid/almanac.png'
        element={'id':'tile','type':'text','title_text':'internal Copy','rich_content_json':[
            {'type':'h2','children':[{'text':'Field guide (Copy)'}]},
            {'type':'bulleted-list','children':[{'type':'li','children':[{'text':'Read this','bold':True}]}]},
            {'type':'image','url':url,'alt':'Two labeled axes','children':[]},
            {'type':'code-block','children':[{'text':'  original\n    indentation'}]}]}
        r=V.presentation(DASH,element,[],approved_images=[url],source_instance='https://source.example.invalid')
        md=property_values(r,'text.markdown')[0]
        self.assertIn('## Field guide',md)
        self.assertNotIn('internal Copy',md)
        self.assertIn('- **Read this**',md)
        self.assertIn('![Two labeled axes]('+url+')',md)
        self.assertIn('  original\n    indentation',md)
        self.assertEqual(property_values(r,'tile.title_visible'),[False])
        self.assertIn('TX-2',r['requirements'])
        self.assertIn('TX-4',r['requirements'])
        blocked=V.presentation(DASH,element,[],approved_images=[url],source_instance='https://media.example.invalid')
        self.assertFalse(property_values(blocked,'text.markdown'))
        self.assertTrue(any('hosting' in h['reason'] for h in blocked['handoffs']))
        html={'id':'tile','type':'text','body_text_as_html':'  <h2>Glossary</h2>\n   <p>Use <b>labels</b>.</p>'}
        self.assertIn('## Glossary',property_values(V.presentation(DASH,html,[]),'text.markdown')[0])
        html['body_text_as_html']='<h2 onclick="run()">Glossary</h2>'
        self.assertFalse(property_values(V.presentation(DASH,html,[]),'text.markdown'))

    def test_repeated_placements_and_content_width_gates(self):
        # LY-1, LY-3. Preserve different shell visibility for the same query in two layouts.
        dash=copy.deepcopy(DASH)
        dash['dashboard_layouts'].append({'id':'mobile','dashboard_tab_id':'t','dashboard_layout_components':[
               {'id':'loc','dashboard_element_id':'tile','width':4,'height':3,'title_hidden':True}]})
        r=compile_tile({'type':'looker_grid'},dashboard=dash,element={'title_hidden':False})
        self.assertEqual([(p['layout_id'],p['placement_id']) for p in r['placements']],[('desk','loc'),('mobile','loc')])
        self.assertEqual(property_values(r,'tile.title_visible'),[True,False])
        op=[op for op in r['operations'] if op.get('layout_id')=='mobile'][0]
        self.assertEqual(op['placement_id'],'loc')
        self.assertEqual(r['placements'][1]['layout']['width'],4)
        self.assertIn('1280',r['requirements']['LY-3'][0])

    def test_linked_suggestions_fixed_filters_and_not_null(self):
        # FL-1–3. A default control and a suggestion dependency have distinct effects.
        dash={**DASH,'dashboard_filters':[{'name':'Site','default_value':''},
              {'name':'Location','listens_to_filters':['Site']}]}
        r=compile_tile({'type':'looker_grid'},query={'filters':{'label':'North','target':'-NULL'}},
                       dashboard=dash,element={'listen':{'Site':'label'}})
        self.assertEqual(property_values(r,'control.suggestion_parents'),[{'child':'Location','parents':['Site']}])
        self.assertEqual({h['rule_id'] for h in r['handoffs']},{'FL-2','FL-3'})
        self.assertFalse(any(op['scope']=='semantic' and op['property']=='control.suggestion_parents' for op in r['operations']))

    def test_setting_paths_conflicts_empty_values_and_inherited_overrides(self):
        element={'vis_config':{'series_labels':{'count':'New'},'unknown/key~':False,'hidden_fields':[]},
                 'result_maker':{'vis_config':{'series_labels':{'target':'Threshold'},'size_to_fit':False}}}
        r=compile_tile({'type':'looker_grid','series_labels':{'count':'Old'},'hidden_fields':['target']},element=element)
        rows={s['path']:s for s in r['settings']}
        self.assertEqual(len(rows),len(r['settings']))
        self.assertIs(rows['/components/bound/element/vis_config/unknown~1key~0']['value'],False)
        self.assertEqual(rows['/components/bound/element/vis_config/unknown~1key~0']['disposition'],'unsupported')
        self.assertIs(rows['/components/bound/query/vis_config/hidden_fields/0']['effective'],False)
        self.assertEqual(rows['/components/bound/element/vis_config/hidden_fields']['value'],[])
        self.assertFalse(property_values(r,'table.hidden_fields'))
        self.assertEqual(property_values(r,'table.size_to_fit'),[False])
        resolved=A.M.visual_spec({'fields':['count','target'],'vis_config':{'series_labels':{'count':'Old'}}},element)
        self.assertEqual(resolved['source_headers'],{'count':'New','target':'Threshold'})

    def test_source_inputs_stay_immutable(self):
        cfg={'type':'looker_grid','column_order':['count'],'conditional_formatting':[{'value':0}]}
        original=copy.deepcopy(cfg)
        compile_tile(cfg)
        self.assertEqual(cfg,original)

    def test_public_fidelity_cli_on_a_pinned_original_capture(self):
        import json
        import subprocess
        import sys
        fixtures_spec=importlib.util.spec_from_file_location('source_parity_integration_fixture',Path(__file__).with_name('test_looker_parity.py'))
        fixtures=importlib.util.module_from_spec(fixtures_spec)
        fixtures_spec.loader.exec_module(fixtures)
        fixture=fixtures.Parity()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        key=A.plan(fixture.cap,['tile-kpi'])['cases'][0]['binding_id']
        meta={'fields':{'stock.site':{'target':'catalog.site','label':'Site','type':'string'},
              'stock.available':{'target':'catalog.units','label':'Available','type':'number'}},
              'palette_catalog':{},'reference':'synthetic capture crosswalk','presentation':{'category_field':'stock.site'}}
        pin=fixture.file('metadata.json',meta)
        request={'capture':fixture.pin(fixture.capfile),'scope':['tile-kpi'],'metadata':{key:pin}}
        manifest=fixture.root/'fidelity-spec.json'
        manifest.write_bytes(A.F.encoded(request))
        result=subprocess.run([sys.executable,'-I','-S','-B',str(SCRIPT),'fidelity','--spec',str(manifest),
                              '--directory',str(fixture.root/'result')],check=True,capture_output=True,text=True)
        fidelity=json.loads(Path(json.loads(result.stdout)['output']).read_bytes())
        asset=fidelity['assets'][0]
        self.assertEqual(asset['cases'][0]['binding_id'],key)
        self.assertEqual(property_values(asset['visual_parity'],'chart.type'),['single_value'])
        self.assertGreater(len(asset['visual_parity']['placements']),0)
        self.assertFalse(fidelity['rendered_parity_verified'])

    def test_tile_labels_override_defaults_and_html_translates_as_inert_data(self):
        color='<span style="color:#112233">{{ rendered_value }}</span>'
        bar='<progress value="{{ value }}" max="250"></progress>'
        r=compile_tile({'type':'looker_grid','series_labels':{'count':'Units'}},context={'field_settings':{
              'count':{'label':'Default Label','html':color},'target':{'html':bar}}})
        self.assertEqual(property_values(r,'field.labels'),[{'d.units':'Units'}])
        self.assertEqual(property_values(r,'field.colors'),[{'d.units':'#112233'}])
        self.assertEqual(property_values(r,'field.progress'),[{'d.target':{'minimum':0,'maximum':250}}])
        self.assertFalse(any('{{' in str(op['value']) for op in r['operations']))

    def test_malformed_display_setting_is_retained_without_blocking_the_plan(self):
        source={'fields':['count'],'vis_config':{'type':'looker_grid','conditional_formatting':False,
                                               'series_colors':['unexpected']}}
        v=A.M.captured_visual(source,{})
        self.assertIn('source_visual_gap',v)
        r=compile_tile(source['vis_config'])
        self.assertIs(next(row['value'] for row in r['settings'] if row['path'].endswith('conditional_formatting')),False)
        self.assertFalse(property_values(r,'table.conditional_formatting'))
