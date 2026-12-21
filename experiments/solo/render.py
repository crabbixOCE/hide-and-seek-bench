"""Insert the verified final summary into each archived match viewer."""
import json
from .run import HERE


def update():
    data=json.loads((HERE/'metrics.json').read_text())
    for family in ['terra_sol','nine_hour']:
        path=HERE.parent/family/'replay.html'
        html=path.read_text()
        marker='<div id="target" class="little"></div>'
        assert marker in html
        rows=[v for k,v in sorted(data.items()) if k.startswith(family+'/')]
        if 'id="postgame"' not in html:
            html=html.replace(marker,marker+'<div id="postgame" style="margin:10px 0;line-height:1.65"></div>')
        lines=html.splitlines()
        lines=[s for s in lines if not s.startswith('const postgameData=')]
        i=next(i for i,s in enumerate(lines) if "txt('target'," in s)
        lines.insert(i+1,'const postgameData='+json.dumps(rows,separators=(',',':'))+""";const m=postgameData[game],mins=x=>(x/60).toFixed(1)+' min';txt('postgame','Final deduction · '+m.question_eliminations+' eliminated by clues · '+m.bits_per_question+' bits/question · '+m.bits_per_question_minute+' bits/min of questions. '+(m.identified_s==null?'No unique stop before timeout.':'After identification · '+mins(m.post_id_s)+(m.captured?' to capture':' observed before timeout')+' · '+mins(m.breakdown_s.wait||0)+' waiting · '+mins(m.oracle_s)+' fastest solo route.'));""")
        html='\n'.join(lines)+'\n'
        html=html.replace('CC BY 4.0 · Straight links between stops','<a style="color:inherit" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · Straight links between stops')
        path.write_text(html)


if __name__=='__main__':
    update()
