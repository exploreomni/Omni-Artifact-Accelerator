"""Bounded order-independent, duplicate-preserving comparison and CSV pivot decoding."""
import csv
import io
import json
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, localcontext


def need(ok, reason):
    if not ok:
        raise ValueError('looker.parity.' + reason)


def number(value):
    need(type(value) in (str, int, float, Decimal) and len(str(value)) <= 128, 'number_required')
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValueError('looker.parity.invalid_decimal') from None
    need(result.is_finite() and -200 <= result.as_tuple().exponent <= 200, 'finite_bounded_decimal_required')
    return result


def decimal_eq(x, y, tol):
    with localcontext() as ctx:
        ctx.prec = 600
        return abs(x-y) <= tol


def rows(raw, profile, decode, stats=None):
    """Each CSV position must be explicitly mapped; duplicated headers are never dictionary keys."""
    need(isinstance(raw,bytes) and isinstance(profile,dict), 'result_profile_required')
    if profile == {'format':'json'}:
        decode(raw)  # Existing parser rejects duplicate keys, unsafe numbers and excessive depth.
        data = json.loads(raw.decode('utf-8-sig'), parse_float=Decimal)
        need(isinstance(data,list) and len(data) <= 100000 and all(isinstance(r,dict) for r in data), 'expected_flat_json_array')
        if stats is not None:
            stats["raw_rows"] = len(data)
        return data
    need(set(profile) == {'format','headers','columns','null_token'} and profile['format']=='csv' and
         isinstance(profile['headers'],list) and 0 < len(profile['headers']) <= 1000 and
         isinstance(profile['columns'],list) and len(profile['columns']) == len(profile['headers']) and
         all(isinstance(h,str) for h in profile['headers']) and
         (profile['null_token'] is None or isinstance(profile['null_token'],str)), 'csv_ordinal_profile_required')
    stream=csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
    need(next(stream,None) == profile['headers'], 'csv_headers_changed')
    groups, dimensions = {}, {}
    seen_ord = set()
    for col in profile['columns']:
        need(isinstance(col,dict) and set(col) in ({'ordinal','field'}, {'ordinal','field','pivot'}) and
             type(col['ordinal']) is int and col['ordinal'] in range(len(profile['headers'])) and
             col['ordinal'] not in seen_ord and isinstance(col['field'],str) and col['field'], 'csv_ordinal_mapping')
        n, field = col['ordinal'], col['field']
        seen_ord.add(n)
        if 'pivot' not in col:
            need(field not in dimensions, 'duplicate_dimension')
            dimensions[field]=n
        else:
            pivot=col['pivot']
            need(isinstance(pivot,dict) and pivot and all(isinstance(k,str) and k and type(v) in (str,int,bool,type(None)) for k,v in pivot.items()),'typed_pivot_required')
            key = json.dumps(pivot,sort_keys=True)
            coords = groups.setdefault(key, (pivot,{}))[1]
            need(field not in coords, 'duplicate_pivot_measure')
            coords[field]=n
    if groups:
        first_pivot, first_values = next(iter(groups.values()))
        for pivot, values in groups.values():
            need(set(pivot)==set(first_pivot) and set(values)==set(first_values) and
                 not (set(dimensions)&(set(pivot)|set(values)) or set(pivot)&set(values)), 'incomplete_or_overlapping_pivot_mapping')
    output=[]
    total = 0
    for line in stream:
        total += 1
        need(len(line)==len(profile['headers']), 'ragged_csv')
        line = [None if profile['null_token'] is not None and cell==profile['null_token'] else cell for cell in line]
        base={field:line[n] for field,n in dimensions.items()}
        if groups:
            for pivot, values in groups.values():
                output.append({**base,**pivot,**{field:line[n] for field,n in values.items()}})
        else:
            output.append(base)
        need(len(output)<=100000, 'expanded_row_limit')
    if stats is not None:
        stats["raw_rows"] = total
    return output


def column_value(value, kind):
    if value is None:
        return None
    if kind == 'number':
        return number(value)
    if kind == 'boolean':
        if value in ('true','false'):
            return value == 'true'
        need(type(value) is bool, 'boolean_value_required')
    else:
        need(isinstance(value,str),'string_value_required')
    return value


def matched(left, right, tolerances):
    """Maximum cardinality matching, including ambiguous duplicates inside tolerance."""
    if Counter(left)==Counter(right):
        return len(left)
    approx=[i for i,t in enumerate(tolerances) if t]
    if not approx:
        return sum((Counter(left)&Counter(right)).values())
    # Buckets already share every exact value and every NULL position.
    if len(approx)==1:
        i=approx[0]
        a,b=sorted(row[i] for row in left),sorted(row[i] for row in right)
        l=r=count=0
        while l<len(a) and r<len(b):
            if a[l] is None or decimal_eq(a[l],b[r],tolerances[i]):
                count+=1; l+=1; r+=1
            elif a[l]<b[r]:
                l+=1
            else:
                r+=1
        return count
    need(max(len(left),len(right))<=160,'ambiguous_tolerance_group_requires_narrower_scope')
    edges=[[j for j,b in enumerate(right) if all(a[i] is None or decimal_eq(a[i],b[i],tolerances[i]) for i in approx)] for a in left]
    assigned={}
    def augment(i, seen):
        for j in edges[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in assigned or augment(assigned[j],seen):
                assigned[j]=i
                return True
        return False
    return sum(augment(i,set()) for i in range(len(left)))


def mismatch_diagnostics(indexed, columns, tolerances, arithmetic):
    """Describe observed result differences without disclosing row values or inferring SQL causes."""
    source, target = [Counter(row for bucket in side.values() for row in bucket) for side in indexed]
    common = source.keys() & target.keys()
    source_only = len(source) - len(common)
    target_only = len(target) - len(common)
    changed_counts = sum(source[row] != target[row] for row in common)
    observations = []
    if arithmetic['missing_rows']:
        observations.append('source_rows_without_target_match')
    if arithmetic['extra_rows']:
        observations.append('target_rows_without_source_match')
    if changed_counts:
        observations.append('shared_exact_rows_have_different_occurrence_counts')
    numeric = [i for i, col in enumerate(columns) if col['type'] == 'number']
    diagnostic = {'observations':observations, 'source_only_distinct_exact_rows':source_only,
                  'target_only_distinct_exact_rows':target_only, 'shared_exact_row_counts_changed':changed_counts,
                  'cause_established':False}
    if changed_counts and not source_only and not target_only:
        diagnostic.update(summary='only_exact_duplicate_multiplicities_differ',
                          investigate=['Review join grain and repeated source or target records.'])
        return diagnostic

    diagnostic['summary'] = 'unmatched_result_rows'
    diagnostic['investigate'] = ['Review selected populations and mapped fields for the unmatched rows.']
    # Count samples and qualify complete buckets only; never sample a subset and call it the whole group.
    if not numeric:
        return diagnostic
    budget = 500000
    if (len(source) + len(target)) * len(columns) > budget:
        diagnostic['numeric_detail'] = 'local_diagnostic_budget_reached'
        return diagnostic
    keys = [i for i, col in enumerate(columns) if col['type'] != 'number']
    sides = []
    for counts in (source, target):
        groups = defaultdict(list)
        for row, occurrences in counts.items():
            groups[tuple(row[i] for i in keys)].append((row, occurrences))
        sides.append(groups)
    left, right = sides
    examined = 0
    out_of_band = Counter()
    null_counts = Counter()
    for key in left.keys() & right.keys():
        a, b = left[key], right[key]
        if sum(n for _, n in a) != sum(n for _, n in b):
            continue
        examined += 1
        for i in numeric:
            na, nb = [sum(n for row, n in rows if row[i] is None) for rows in (a,b)]
            if na != nb:
                null_counts[i] += 1
                continue
            # For one numeric column, a sorted pairing is feasible iff any pairing is.
            # Keep duplicates compressed, so high multiplicity cannot increase this work.
            av, bv = [sorted((row[i], n) for row, n in rows if row[i] is not None) for rows in (a,b)]
            ai = bi = used_a = used_b = 0
            while ai < len(av):
                x, nx = av[ai]
                y, ny = bv[bi]
                if not decimal_eq(x,y,tolerances[i]):
                    out_of_band[i] += 1
                    break
                consumed = min(nx - used_a, ny - used_b)
                used_a += consumed
                used_b += consumed
                if used_a == nx:
                    ai += 1
                    used_a = 0
                if used_b == ny:
                    bi += 1
                    used_b = 0
    diagnostic['equal_size_nonnumeric_groups_checked'] = examined
    for counts, kind in ((out_of_band,'numeric_values_outside_tolerance'),(null_counts,'numeric_null_counts_differ')):
        if counts:
            observations.append(kind)
            indices = sorted(counts)
            diagnostic[kind] = {'affected_column_count':len(indices),
                                'columns':[{'ordinal':i,'groups':counts[i]} for i in indices[:16]]}
    if out_of_band:
        diagnostic['summary'] = 'numeric_distributions_differ_within_comparable_groups'
        diagnostic['investigate'].append('Review numeric field expressions, aggregation and precision at the captured grain.')
    if null_counts:
        diagnostic['investigate'].append('Review missing-value handling in the mapped fields.')
    return diagnostic


def compare_rows(source, target, columns, *, diagnose=False):
    need(isinstance(columns,list) and 0 < len(columns)<=256, 'column_mapping_required')
    tolerances=[]
    for c in columns:
        need(isinstance(c,dict) and {'source','target','type'} <= set(c) <= {'source','target','type','source_field','target_field','absolute_tolerance','basis'} and
             all(isinstance(c[k],str) and c[k] for k in ('source','target')) and c['type'] in {'number','string','boolean'}, 'column_mapping_invalid')
        t=number(c.get('absolute_tolerance',0))
        need(t>=0 and (not t or c['type']=='number' and isinstance(c.get('basis'),str) and c['basis'].strip()),'tolerance_basis_required')
        tolerances.append(t)
    indexed=[]
    for side,data in (('source',source),('target',target)):
        fields=[c[side] for c in columns]
        need(len(set(fields))==len(fields),'duplicate_field_mapping')
        buckets=defaultdict(list)
        for row in data:
            need(set(row)==set(fields),'unmapped_result_column')
            values=tuple(column_value(row[c[side]],c['type']) for c in columns)
            key=tuple(v if not t else (v is None) for v,t in zip(values,tolerances))
            buckets[key].append(values)
        indexed.append(buckets)
    a,b=indexed
    count=sum(matched(a[k],b[k],tolerances) for k in a.keys() & b.keys())
    result = {'source_rows':len(source),'target_rows':len(target),'matched_rows':count,
            'missing_rows':len(source)-count,'extra_rows':len(target)-count,'order':'multiset'}
    if diagnose and (result['missing_rows'] or result['extra_rows']):
        result['diagnostics'] = mismatch_diagnostics(indexed, columns, tolerances, result)
    return result
