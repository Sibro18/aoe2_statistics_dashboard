"""Pure calculations for the per-match four-table summary."""

from statistics import median


def game_summary(raw, width=300):
    if raw is None:
        return None
    roster = raw['roster']
    def bracket_values(player, metric, key):
        elo=player['elo_start']
        if elo is None or not player.get('is_rated', 1):
            return None, None, None
        values=[]
        source=player.get('benchmarks') or {}
        source_key = 'researches' if key in {'clicked_at_ms','finished_at_ms'} else 'farms' if key == 'farms' else 'apm'
        rows=source.get(source_key, roster)
        if source_key == 'researches' and rows is not roster:
            grouped={}
            for event in rows: grouped.setdefault(event['match_player_id'],[]).append(event)
            rows=[{'researches':events} for events in grouped.values()]
        for game_player in rows:
            vals=metric(game_player)
            if vals is not None and key in vals and vals[key] is not None:
                values.append(vals[key])
        return median(values) if values else None, len(values), (elo-width,elo+width)

    def compare(player, value, metric, key):
        base,n,band=bracket_values(player,metric,key)
        return {'value':value,'median':base,'n':n,'diff':value-base if value is not None and base is not None else None,
                'elo_band':band,'elo_source':'replay-derived starting Elo' if player['elo_start'] is not None else None}

    research=[]
    tech_names={}
    for p in roster:
        for r in p['researches']:
            tech_names.setdefault((r['tech_id'],r['category']),set()).add(r['tech_name'])
    techs=sorted(tech_names,key=lambda x:(min(n.casefold() for n in tech_names[x]),x[1],x[0]))
    for tech_id,category in techs:
        name=sorted(tech_names[(tech_id,category)],key=str.casefold)[0]
        row={'tech_id':tech_id,'name':name,'category':category,'players':[]}
        for player in roster:
            def rmetric(gp,k):
                events=gp['researches'] if 'researches' in gp else [r for r in gp.get('researches',[]) if r.get('match_player_id')==gp.get('match_player_id')]
                samples=[r[k] for r in events if r['tech_id']==tech_id and r['category']==category and r.get(k) is not None]
                return {k:median(samples)} if samples else None
            clicked=[r.get('clicked_at_ms') for r in player['researches'] if r['tech_id']==tech_id and r['category']==category and r.get('clicked_at_ms') is not None]
            finished=[r.get('finished_at_ms') for r in player['researches'] if r['tech_id']==tech_id and r['category']==category and r.get('finished_at_ms') is not None]
            row['players'].append({'number':player['player_number'],'name':player['current_name'],
                'clicked':compare(player,median(clicked) if clicked else None,lambda g:rmetric(g,'clicked_at_ms'),'clicked_at_ms'),
                'finished':compare(player,median(finished) if finished else None,lambda g:rmetric(g,'finished_at_ms'),'finished_at_ms')})
        research.append(row)

    farms=[]
    for number in range(1,16):
        row={'number':number,'players':[]}
        if not any(number in {f['farm_no'] for f in p['farms']} for p in roster): continue
        for player in roster:
            value=next((f['issued_at_ms'] for f in player['farms'] if f['farm_no']==number),None)
            def fmetric(g):
                v=next((f['issued_at_ms'] for f in g['farms'] if f['farm_no']==number),None) if 'farms' in g else (g['issued_at_ms'] if g['farm_no']==number else None)
                return {'farms':v} if v is not None else None
            row['players'].append({'number':player['player_number'],'name':player['current_name'],'timing':compare(player,value,fmetric,'farms')})
        farms.append(row)

    apm_keys=('apm_min','apm_median','apm_max','eapm_min','eapm_median','eapm_max','apm_efficiency')
    apm=[]
    for key in apm_keys:
        row={'metric':key,'players':[]}
        for player in roster:
            val=player['apm'].get(key)
            row['players'].append({'number':player['player_number'],'name':player['current_name'],'value':compare(player,val,lambda g:g,key)})
        apm.append(row)

    units=[]
    for player in roster:
        units.append({'number':player['player_number'],'name':player['current_name'],'entries':player['units']})
    return {**raw,'research':research,'farms':farms,'apm':apm,'units':units}
