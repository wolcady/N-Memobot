/* N-Memobot N6 köprüsü — UI-V2 prototipinin (ui/v2.html @ fde4a57) üstüne yüklenir; prototip dosyası en az değişir.
   Kurallar: örnek veri gösterilmez; gerçek karşılığı olmayan her öğe 'BEKLİYOR · faz' der (ui_inventory.json);
   veri yoksa '—' / 'VERİ YOK' / 'UNKNOWN'. Yazma işlemleri onay adımlı (prompt/confirm). Durdurma anahtarı asla
   otomatik doldurulmaz. Fonksiyonlar window.X = ... ile değiştirilir (orijinal önce saklanır). */
(function(){
'use strict';
const O={};                                   // orijinaller
['fetchJSON','renderAgents','renderEqEdge','renderSeason','renderFees','renderDashTiming','renderPerfTimingReal',
 'renderNews','renderBildirimler','renderAyarlar','renderRisk','kontrolRealEval','hcCls','hcLbl','renderBtManuelReal',
 'stratRealGroupItems','ayarConnectionsReal','ayarAppearance','renderPanoReal','saveOneR','doSync','kontrolRealNodeCard'].forEach(k=>{ O[k]=window[k]; });

/* ---------------- faz bekleyen uçlar: 501 + pending_phase ---------------- */
window.NM_PENDING={};
window.fetchJSON=async function(url){
  try{
    const r=await fetch(url,{headers:{'Accept':'application/json'}});
    if(r.status===501){ try{ const j=await r.json(); NM_PENDING[url.split('?')[0]]=j.pending_phase||'?'; }catch(e){} return null; }
    if(!r.ok) return null; return await r.json();
  }catch(e){ return null; }
};
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(v,d)=>v==null||Number.isNaN(v)?'—':Number(v).toFixed(d==null?2:d);
const when=ms=>ms?istDate(ms).date+' '+istDate(ms).hm:'—';
function pendTag(ph){ return '<span class="pill off nm-bekliyor" title="Bu özellik '+esc(ph)+' fazında">BEKLİYOR · '+esc(ph)+'</span>'; }
function pendingPanel(title,ph,why,extra){
  return '<div class="panel nm-pending" data-phase="'+esc(ph)+'" style="border-style:dashed">'+
    '<h3 style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">'+esc(title)+' '+pendTag(ph)+'</h3>'+
    '<p class="mut" style="font-size:12.5px;margin:6px 0 0">'+esc(why)+'</p>'+(extra||'')+'</div>';
}
window.nmPendingPanel=pendingPanel;
function pendingScreen(secId,title,ph,why,extra){
  const s=document.getElementById(secId); if(!s) return;
  s.innerHTML='<div style="margin-bottom:14px"><p class="hello" style="font-size:20px">'+esc(title)+'</p>'+
    '<p class="sub">Bu ekran bir sonraki fazda gerçek veriye bağlanacak — örnek veri gösterilmez.</p></div>'+
    pendingPanel(title,ph,why,extra);
}

/* ---------------- tüm ekran BEKLİYOR ---------------- */
/* ---------------- Quant Lab (RES/REP · UI-14): gerçek kaynaklar (/api/quant) ---------------- */
async function qlLoad(id,title,sub){
  const sec=document.getElementById(id); if(!sec) return null;
  if(!sec.dataset.nm) sec.innerHTML='<p class="mut">Yükleniyor…</p>'; sec.dataset.nm='1';
  const q=await fetchJSON('/api/quant');
  const head='<div style="margin-bottom:14px"><p class="hello" style="font-size:20px">'+esc(title)+' <span class="livetag">CANLI</span></p><p class="sub">'+esc(sub)+'</p></div>';
  if(!q){ sec.innerHTML=head+'<div class="panel"><p class="mut">VERİ YOK — /api/quant okunamadı</p></div>'; return null; }
  return {sec,q,head};
}
const qv=x=>x==null?'—':(typeof x==='number'?Number(x).toFixed(3):esc(typeof x==='object'?JSON.stringify(x):x));
const qpill=s=>'<span class="pill '+({PASSED:'ok',FAILED:'bad',APPROVED:'ok',PENDING:'warn',REJECTED:'bad',RETIRED:'off',UNRATED:'off'}[s]||'off')+'">'+esc(s||'—')+'</span>';
function qlEmpty(t){ return '<p class="mut" style="font-size:12.5px">'+t+'</p>'; }
window.renderQlOverview=async function(){
  const L=await qlLoad('scr-ql-overview','Quant Lab · Genel Bakış','Champion (canlı ayar) – challenger (onay bekleyen sürüm) · canlı Demo performansı · istatistik ve bulut durumu'); if(!L) return;
  const {q}=L, t=q.tuning||{}, h=t.history||{}, pend=t.pending||[], lp=q.live_perf_30d||{}, st=q.stats||{}, sm=st.summary||{};
  const sids=[...new Set([...Object.keys(q.active||{}).filter(k=>q.active[k]),...Object.keys(t.latest||{}),...pend.map(p=>p.strategy_id)])].sort();
  let x=L.head+'<div class="grid4"><div class="card"><div class="lbl">Aktif strateji</div><div class="val">'+Object.values(q.active||{}).filter(Boolean).length+'</div></div>'+
    '<div class="card"><div class="lbl">Optimizasyon koşusu</div><div class="val">'+Object.keys(t.latest||{}).length+'</div><div class="ctx">strateji başına son</div></div>'+
    '<div class="card"><div class="lbl">Onay bekleyen</div><div class="val">'+pend.length+'</div><div class="ctx">challenger</div></div>'+
    '<div class="card"><div class="lbl">İstatistik gözlem</div><div class="val">'+esc(sm.running==null?'—':sm.running)+'</div><div class="ctx">ekonomik doğrulanmış '+esc(sm.validated==null?'—':sm.validated)+'</div></div></div>';
  x+='<div class="panel"><h3>Champion – challenger</h3><p class="mut" style="font-size:11.5px">'+esc(q.note)+'</p>'+(sids.length?'<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Strateji</th><th>Champion (canlı sürüm)</th><th>Canlı 30g</th><th>Challenger</th><th>Challenger OOS net %</th><th>Olgunluk</th></tr></thead><tbody>'+
    sids.map(sid=>{ const c=pend.find(p=>p.strategy_id===sid), p=lp[sid]||{};
      return '<tr><td><b>'+esc(sid)+'</b></td><td>v'+esc((h.live_version||{})[sid]||0)+' <span class="mut">'+esc(JSON.stringify((q.live_params||{})[sid]||{})).slice(0,60)+'</span></td><td>'+(p.n?p.n+' işlem · net '+fmt(p.net_usdt)+(p.small_sample?' <span class="mut">(az örnek)</span>':''):'<span class="mut">işlem yok</span>')+'</td>'+
        '<td>'+(c?'v'+esc(c.version)+' '+qpill('PENDING'):'—')+'</td><td>'+(c?qv(((c.holdout||{}).metrics||{}).net_return_pct):'—')+'</td><td>'+(c?esc((c.maturity||{}).status||'—'):'—')+'</td></tr>'; }).join('')+'</tbody></table></div>':qlEmpty('Henüz aktif strateji ya da optimizasyon koşusu yok.'))+'</div>';
  const cl=q.cloud||{};
  x+='<div class="panel"><h3>Bulut optimizasyonu</h3><div class="togglerow"><span>Senkron</span><span class="mut">'+(cl.enabled?'açık':'kapalı')+' · son kontrol '+when(cl.last_check_ms)+' · içe aktarılan '+esc(cl.imported_count==null?'—':cl.imported_count)+(cl.last_error?' · hata: '+esc(cl.last_error):'')+'</span></div></div>';
  L.sec.innerHTML=x;
};
window.renderQlFactors=async function(){
  const L=await qlLoad('scr-ql-factors','Quant Lab · Faktörler','İstatistik modellerinin BTCUSDT/ETHUSDT gerçek 15m mumlarındaki son gözlem çıktıları (OBSERVE/SHADOW; karara etkisi yok)'); if(!L) return;
  const st=L.q.stats||{}, ob=st.observe||{}, om=ob.models||{}, ms=st.models||{};
  const byCat={}; (st.models||[]).forEach(m=>{ if(om[m.model_id]) (m.category||['—']).slice(0,1).forEach(c=>(byCat[c]=byCat[c]||[]).push(m)); });
  let x=L.head+'<div class="panel"><h3>Gözlem kaynağı</h3><p class="mut" style="font-size:11.5px">Son gözlem: '+when(ob.at_ms)+' · mum kapanışı '+when(ob.bar_close_ms)+' · '+esc(ob.source||'—')+' · global '+(st.global_enabled?'AÇIK':'KAPALI')+'</p><button class="btn ghost" onclick="goNav(\'istatistik\')">İstatistik Kütüphanesi ›</button></div>';
  x+=Object.keys(byCat).length?Object.entries(byCat).map(([c,list])=>'<div class="panel"><h3>'+esc(c)+'</h3>'+list.map(m=>'<div class="togglerow"><span><b>'+esc(m.model_id)+'</b> '+esc(m.model_name)+'</span><span style="max-width:62%;text-align:right">'+stShort(om[m.model_id])+'</span></div>').join('')+'</div>').join('')
    :'<div class="panel">'+qlEmpty('Gözlem çıktısı yok: İstatistik Kütüphanesi\'nde global anahtar + model(ler) OBSERVE/SHADOW açılınca her 15m kapanışında burada görünür.')+'</div>';
  L.sec.innerHTML=x;
};
window.renderQlOpt=async function(){
  const L=await qlLoad('scr-ql-opt','Quant Lab · Optimizasyon','Optuna (TPE) koşuları — Otomatik Backtest ve bulut koşularının sonuçları; başlatma/onay Otomatik Backtest ekranında'); if(!L) return;
  const t=L.q.tuning||{}, job=t.job||{}, lat=t.latest||{};
  let x=L.head+'<div class="panel"><div class="togglerow"><span>Yerel iş</span><span class="mut">'+esc(job.state||'IDLE')+(job.strategy?' · '+esc(job.strategy):'')+(job.total?' · '+job.done+'/'+job.total:'')+(job.error?' · '+esc(job.error):'')+'</span></div><button class="btn ghost" onclick="goNav(\'backtest-auto\')">Otomatik Backtest ›</button></div>';
  x+=Object.keys(lat).length?Object.entries(lat).map(([sid,r])=>'<div class="panel"><h3>'+esc(sid)+' <span class="mut" style="font-size:11px">'+esc(r.created_utc||'')+'</span></h3>'+
    '<p class="mut" style="font-size:11.5px">IS '+esc((r.window||{}).start)+' → OOS '+esc((r.window||{}).oos_start)+' → '+esc((r.window||{}).end)+' · deneme '+esc(r.n_completed)+'/'+esc(r.n_trials)+'</p>'+
    '<table class="newstable" style="font-size:11.5px"><thead><tr><th>#</th><th>Parametreler</th><th>Sharpe (IS)</th><th>DSR</th><th>Tutarlılık</th><th>Karar</th></tr></thead><tbody>'+(r.best||[]).map(b=>'<tr><td>'+esc(b.rank)+'</td><td class="mut">'+esc(JSON.stringify(b.params))+'</td><td>'+qv(b.objective)+'</td><td>'+qv(b.dsr)+'</td><td>'+qv(b.consistency)+'</td><td>'+esc(b.verdict||'—')+'</td></tr>').join('')+'</tbody></table>'+
    '<p class="mut" style="font-size:11px;margin-top:6px">Parametre önemi: '+esc(Object.entries(r.importances||{}).map(([k,v])=>k+' '+Number(v).toFixed(2)).join(', ')||'—')+'</p></div>').join('')
    :'<div class="panel">'+qlEmpty('Henüz optimizasyon koşusu yok (Otomatik Backtest ya da bulut planı).')+'</div>';
  L.sec.innerHTML=x;
};
window.renderQlValidate=async function(){
  const L=await qlLoad('scr-ql-validate','Quant Lab · Doğrulama','7 kabul kapısı, §9.3 olgunluk, PBO / DSR (gerçek koşulardan) ve manuel backtest sonuçları'); if(!L) return;
  const t=L.q.tuning||{}, lat=t.latest||{}, bts=L.q.backtests||[];
  const ck=c=>'<div class="togglerow"><span>'+esc(c.label)+'</span><span>'+qv(c.value)+' / '+qv(c.threshold)+' '+qpill(c.status||(c.ok?'PASSED':'FAILED'))+'</span></div>';
  let x=L.head;
  x+=Object.keys(lat).length?Object.entries(lat).map(([sid,r])=>{ const g=r.gates||{}, m=(r.maturity||{}).candidate||{};
    return '<div class="panel"><h3>'+esc(sid)+' · kapılar '+qpill(g.status)+' · olgunluk '+qpill(m.status)+'</h3><p class="mut" style="font-size:11.5px">PBO '+qv((r.pbo||{}).pbo)+' · OOS (dokunulmamış) net % '+qv(((r.holdout||{}).metrics||{}).net_return_pct)+' · temel çizgi net % '+qv(((r.baseline||{}).metrics||{}).net_return_pct)+'</p>'+
      (g.checks||[]).map(ck).join('')+'<h4 style="margin:8px 0 4px">§9.3 olgunluk</h4>'+(m.checks||[]).map(ck).join('')+'</div>'; }).join('')
    :'<div class="panel">'+qlEmpty('Henüz doğrulanacak optimizasyon koşusu yok.')+'</div>';
  x+='<div class="panel"><h3>Manuel backtest sonuçları ('+bts.length+')</h3>'+(bts.length?'<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Koşu</th><th>Strateji</th><th>Dönem</th><th>İşlem</th><th>Net</th><th>Durum</th></tr></thead><tbody>'+
    bts.slice().reverse().map(b=>{ const p=b.params||{}, m=(b.portfolio||{}).metrics||{}; return '<tr><td>'+esc(b.id)+'</td><td>'+esc((p.strategies||[]).join(', ')||'—')+'</td><td class="mut">'+esc((p.start||'')+' → '+(p.end||''))+'</td><td>'+esc(m.trades==null?'—':m.trades)+'</td><td>'+fmt(m.net_pnl_usdt)+' USDT ('+fmt(m.net_return_pct)+'%)</td><td>'+esc(b.integrity_status||'—')+'</td></tr>'; }).join('')+'</tbody></table></div>':qlEmpty('Henüz manuel backtest yok.'))+'</div>';
  L.sec.innerHTML=x;
};
window.renderQlLearn=async function(){
  const L=await qlLoad('scr-ql-learn','Quant Lab · Öğrenme','Öğrenen bileşenler: S11 öncü-gecikmeli model kararları ve onaylı ayar sürümlerinin zaman çizgisi (geçmişe uydurma kapıları ile)'); if(!L) return;
  const s11=(L.q.s11||{}).decisions||[], h=(L.q.tuning||{}).history||{};
  let x=L.head+'<div class="panel"><h3>S11 modeli · son kararlar ('+s11.length+')</h3><p class="mut" style="font-size:11.5px">Model her 10 dk sınırından önce ayrı süreçte eğitilir; eksik veri / yakınsamama = tahmin yok. Kaynak: '+esc((L.q.s11||{}).file)+'</p>'+
    (s11.length?'<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Karar</th><th>Durum</th><th>Aday</th><th>İletilmeyen</th><th>Gerekçe</th></tr></thead><tbody>'+
      s11.slice(0,30).map(d=>'<tr><td>'+when(d.decision_ms)+'</td><td>'+esc(d.status)+'</td><td>'+esc((d.candidates||[]).length)+'</td><td>'+esc((d.not_forwarded||[]).length)+'</td><td class="mut">'+esc(d.reason||'')+'</td></tr>').join('')+'</tbody></table></div>':qlEmpty('S11 kararı yok (S11 kapalı ya da henüz çalışmadı).'))+'</div>';
  const ds=h.decisions||[];
  x+='<div class="panel"><h3>Ayar öğrenme döngüsü · kapı kararları ('+ds.length+')</h3>'+(ds.length?ds.slice(0,30).map(d=>'<div class="togglerow"><span>'+when(d.at_ms)+' · '+esc(d.strategy_id)+(d.version?' → aday v'+esc(d.version):'')+' <span class="mut">deneme '+esc((d.trials||[]).join('/'))+'</span></span><span>'+qpill(d.status)+' <span class="mut">'+esc((d.reasons||[]).slice(0,2).join('; '))+'</span></span></div>').join(''):qlEmpty('Henüz optimizasyon sonucu işlenmedi.'))+'</div>';
  L.sec.innerHTML=x;
};
window.renderQlRegistry=async function(){
  const L=await qlLoad('scr-ql-registry','Quant Lab · Model Registry','Strateji ayar sürümleri (tuner) ve istatistik modeli sürümleri/yapılandırma özetleri'); if(!L) return;
  const h=(L.q.tuning||{}).history||{}, vs=h.versions||[], ms=(L.q.stats||{}).models||[];
  let x=L.head+'<div class="panel"><h3>Strateji ayar sürümleri ('+vs.length+')</h3>'+(vs.length?'<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Strateji</th><th>Sürüm</th><th>Durum</th><th>Tarih</th><th>Değişen</th><th>OOS net %</th><th>Karar veren</th></tr></thead><tbody>'+
    vs.slice(0,80).map(v=>'<tr><td>'+esc(v.strategy_id)+'</td><td>v'+esc(v.version)+((h.best||{})[v.strategy_id]&&h.best[v.strategy_id].version===v.version?' <span class="pill ok">en iyi</span>':'')+'</td><td>'+qpill(v.live)+'</td><td>'+when(v.at_ms)+'</td><td class="mut">'+esc(Object.entries(v.diff||{}).map(([k,ab])=>k+' '+ab[0]+'→'+ab[1]).join(', ')||'—')+'</td><td>'+qv(((v.holdout||{}).metrics||{}).net_return_pct)+'</td><td>'+esc(v.decided_by||'—')+'</td></tr>').join('')+'</tbody></table></div>':qlEmpty('Henüz sürüm yok.'))+'</div>';
  x+='<div class="panel"><h3>İstatistik modelleri ('+ms.length+')</h3><div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Model</th><th>Sürüm</th><th>Yapılandırma özeti</th><th>Mod</th><th>Ekonomik</th></tr></thead><tbody>'+
    ms.map(m=>'<tr><td>'+esc(m.model_id)+' '+esc(m.model_name)+'</td><td>'+esc(m.version)+'</td><td class="mut">'+esc(m.configuration_hash)+'</td><td>'+esc(m.execution_mode)+'</td><td>'+esc(m.economic_validation)+'</td></tr>').join('')+'</tbody></table></div></div>';
  L.sec.innerHTML=x;
};
window.renderBtAuto=async function(){
  const s=document.getElementById('scr-backtest-auto'); if(!s) return;
  if(!s.dataset.nm) s.innerHTML='<p class="mut">Yükleniyor…</p>';
  s.dataset.nm='1';
  const [t,cfg]=await Promise.all([fetchJSON('/api/tuning/status'),fetchJSON('/api/backtest/config')]);
  if(!t){ s.innerHTML=pendingPanel('Otomatik Backtest','N5-03','/api/tuning/status okunamadı — VERİ YOK'); return; }
  const sids=((cfg&&cfg.strategies)||[]).filter(x=>x.available).map(x=>x.strategy_id);
  const job=t.job||{};
  const pct=job.total?Math.round(100*job.done/job.total):null;
  const ck=c=>'<span class="pill '+({PASSED:'ok',FAILED:'bad',UNRATED:'off','BEKLİYOR':'warn'}[c.status]||(c.ok?'ok':'bad'))+'">'+esc(c.status||(c.ok?'GEÇTİ':'KALDI'))+'</span>';
  const val=x=>x==null?'—':(typeof x==='object'?esc(JSON.stringify(x)):esc(typeof x==='number'?Number(x).toFixed(3):x));
  let h='<div style="margin-bottom:14px"><p class="hello" style="font-size:20px">Otomatik Backtest <span class="livetag">CANLI</span></p><p class="sub">Optuna (TPE) · tek motor (Nautilus, canlıyla aynı kod) · dokunulmamış OOS · 7 kabul kapısı + §9.3 olgunluk · ayar ancak "canlıya al" onayıyla değişir</p></div>';
  h+='<div class="panel"><h3>Yeni optimizasyon</h3><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">'+
    '<select id="nmOpS">'+sids.map(x=>'<option>'+esc(x)+'</option>').join('')+'</select>'+
    '<label class="mut">Başlangıç <input id="nmOpA" type="date"></label><label class="mut">OOS başı <input id="nmOpO" type="date"></label><label class="mut">Bitiş <input id="nmOpB" type="date"></label>'+
    '<label class="mut">Deneme <input id="nmOpN" type="number" value="50" min="2" max="2000" style="width:80px"></label>'+
    '<button class="btn" onclick="nmOpRun()">Başlat (düşük öncelik)</button></div>'+
    '<p class="mut" style="font-size:11px">Arama yalnız Başlangıç–OOS arasında; OOS–Bitiş hiç görülmez (§9.3 OOS). Hedef PC\'de ağır: 1 yıl/50 deneme saatler sürebilir.</p>'+
    '<div id="nmOpMsg"></div><div class="togglerow"><span>İş durumu</span><span class="mut">'+esc(job.state||'IDLE')+(job.strategy?' · '+esc(job.strategy):'')+(pct!=null?' · %'+pct:'')+(job.error?' · '+esc(job.error):'')+(job.gates?' · kapılar '+esc(job.gates)+' · olgunluk '+esc(job.maturity):'')+'</span></div></div>';
  const pend=t.pending||[];
  h+='<div class="panel"><h3>Onay bekleyen sürümler ('+pend.length+')</h3>'+(pend.length?pend.map(v=>
    '<div class="togglerow"><span><b>'+esc(v.strategy_id)+' v'+v.version+'</b> · '+esc(Object.entries(v.diff||{}).map(([k,ab])=>k+' '+ab[0]+'→'+ab[1]).join(', '))+
    ' · OOS net % '+val(((v.holdout||{}).metrics||{}).net_return_pct)+' · olgunluk '+esc((v.maturity||{}).status||'—')+'</span><span>'+
    '<button class="btn" onclick="nmTu(\'approve\',\''+esc(v.strategy_id)+'\','+v.version+')">Canlıya al</button> '+
    '<button class="btn ghost" onclick="nmTu(\'reject\',\''+esc(v.strategy_id)+'\','+v.version+')">Reddet</button></span></div>').join(''):'<p class="mut" style="font-size:12.5px">Bekleyen sürüm yok.</p>')+'<div id="nmTuMsg"></div></div>';
  Object.entries(t.latest||{}).forEach(([sid,r])=>{
    const g=r.gates||{}, m=(r.maturity||{}).candidate||{};
    h+='<div class="panel"><h3>'+esc(sid)+' · son koşu <span class="mut" style="font-size:11px">'+esc(r.created_utc||'')+'</span></h3>'+
      '<p class="mut" style="font-size:11.5px">IS '+esc((r.window||{}).start)+' → OOS '+esc((r.window||{}).oos_start)+' → '+esc((r.window||{}).end)+' · deneme '+esc(r.n_completed)+'/'+esc(r.n_trials)+' · PBO '+val((r.pbo||{}).pbo)+'</p>'+
      '<h4 style="margin:8px 0 4px">Kabul kapıları: '+esc(g.status||'—')+'</h4>'+(g.checks||[]).map(c=>'<div class="togglerow"><span>'+esc(c.label)+'</span><span>'+val(c.value)+' / '+val(c.threshold)+' '+ck(c)+'</span></div>').join('')+
      '<h4 style="margin:8px 0 4px">§9.3 olgunluk (aday): '+esc(m.status||'—')+'</h4>'+(m.checks||[]).map(c=>'<div class="togglerow"><span>'+esc(c.label)+'</span><span>'+val(c.value)+' / '+val(c.threshold)+' '+ck(c)+'</span></div>').join('')+
      '<h4 style="margin:8px 0 4px">En iyi adaylar (IS)</h4>'+(r.best||[]).map(b=>'<div class="togglerow"><span>#'+b.rank+' '+esc(JSON.stringify(b.params))+'</span><span class="num">Sharpe '+val(b.objective)+' · DSR '+val(b.dsr)+' · tutarlılık '+val(b.consistency)+' · '+esc(b.verdict||'')+'</span></div>').join('')+
      '<p class="mut" style="font-size:11px">Parametre önemi: '+esc(Object.entries(r.importances||{}).map(([k,v])=>k+' '+Number(v).toFixed(2)).join(', ')||'—')+'</p></div>';
  });
  const hv=(t.history||{}).versions||[];
  h+='<div class="panel"><h3>Sürüm geçmişi</h3>'+(hv.length?hv.slice(0,30).map(v=>'<div class="togglerow"><span>'+esc(v.strategy_id)+' v'+v.version+' · '+when(v.at_ms)+' · '+esc(v.live)+(v.decided_by?' ('+esc(v.decided_by)+')':'')+'</span><span>'+
    (v.live==='RETIRED'?'<button class="btn ghost" onclick="nmTu(\'rollback\',\''+esc(v.strategy_id)+'\','+v.version+')">Bu sürüme dön</button>':'')+'</span></div>').join(''):'<p class="mut" style="font-size:12.5px">Henüz sürüm yok.</p>')+'</div>';
  s.innerHTML=h;
  if(['QUEUED','RUNNING','LOADING_DATA'].includes(job.state)) setTimeout(()=>{ if(document.getElementById('scr-backtest-auto').offsetParent) renderBtAuto(); },10000);
};
window.nmOpRun=async function(){
  const b={strategy:document.getElementById('nmOpS').value,start:document.getElementById('nmOpA').value,oos:document.getElementById('nmOpO').value,
    end:document.getElementById('nmOpB').value,trials:Number(document.getElementById('nmOpN').value)};
  if(!confirm('Otomatik backtest başlasın mı? ('+b.strategy+', '+b.trials+' deneme) Ayar dosyası değişmez.')) return;
  const r=await postJSON('/api/tuning/run',b); const m=document.getElementById('nmOpMsg');
  if(!r.ok){ m.innerHTML='<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>'; return; }
  renderBtAuto();
};
window.nmTu=async function(what,sid,ver){
  const lbl={approve:'CANLIYA AL (Demo strateji parametreleri değişir)',reject:'Reddet',rollback:'Bu sürüme geri dön (parametreler değişir)'}[what];
  if(!confirm(sid+' v'+ver+': '+lbl+'?')) return;
  const r=await postJSON('/api/tuning/'+what,{strategy:sid,version:ver,confirm:true});
  await renderBtAuto(); const m=document.getElementById('nmTuMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">Tamam.'+(r.data&&r.data.warning?' '+esc(r.data.warning):'')+'</div>':'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>';
};
/* Rapor Merkezi (N7-02): prototipin gerçek ekranı + ayar/üret/görüntüle (gerçek uçlar) */
const _raporProto=window.renderRaporReal;
window.renderRaporReal=async function(){
  const sec=document.getElementById('scr-rapor'); if(!sec) return;
  if(!document.getElementById('raporBody')) sec.innerHTML='<div id="raporBody"></div>';
  await _raporProto();
  const el=document.getElementById('raporBody'), v=window.RAPOR_VIEW; if(!el||!v) return;
  el.querySelectorAll('button[onclick^="raporSendReal"]').forEach(b=>{ const id=(b.getAttribute('onclick').match(/'([^']+)'/)||[])[1];
    if(id) b.insertAdjacentHTML('beforebegin','<button class="chip2" onclick="nmRapView(\''+esc(id)+'\')">Görüntüle</button> <button class="chip2" onclick="nmRapGpt(\''+esc(id)+'\')">ChatGPT</button> '); });
  const s=v.settings||{}, ap=s.app_password||{};
  const yd=new Date(Date.now()-86400000+3*3600000).toISOString().slice(0,10);
  const box=document.createElement('div');
  box.innerHTML='<div class="panel" id="nmRapSet"><h3>E-posta ve zamanlama ayarları <span class="livetag">CANLI</span></h3>'+
    '<p class="mut" style="font-size:11.5px">Varsayılan KAPALI: rapor her gün '+esc(s.daily_time)+' (İstanbul) üretilir; e-posta yalnız açıkken gider, her gün bir kez (yeniden gönderim açık onayla). Gmail: ana parola değil, 2 adımlı doğrulamayla üretilen uygulama şifresi. Şifre yalnız bu bilgisayardan girilir, DPAPI ile saklanır, hiçbir yerde geri gösterilmez.</p>'+
    '<div class="togglerow"><span>Gönderen</span><span><input id="nmRpFrom" placeholder="'+esc(s.sender_masked||'ornek@gmail.com')+'" style="width:200px"></span></div>'+
    '<div class="togglerow"><span>Alıcı</span><span><input id="nmRpTo" placeholder="'+esc(s.recipient_masked||'alici@…')+'" style="width:200px"></span></div>'+
    '<div class="togglerow"><span>SMTP sunucu / port</span><span><input id="nmRpHost" value="'+esc(s.smtp_host||'smtp.gmail.com')+'" style="width:150px"> <input id="nmRpPort" type="number" value="'+esc(s.smtp_port||587)+'" style="width:70px"></span></div>'+
    '<div class="togglerow"><span>Günlük saat (İstanbul)</span><span><input id="nmRpTime" value="'+esc(s.daily_time||'00:05')+'" style="width:70px"></span></div>'+
    '<div class="togglerow"><span>E-posta gönderimi</span><span><select id="nmRpOn"><option value="true"'+(s.email_enabled?' selected':'')+'>açık</option><option value="false"'+(s.email_enabled?'':' selected')+'>kapalı</option></select> '+
      '<label class="mut"><input type="checkbox" id="nmRpAuto"'+(s.auto_send?' checked':'')+'> otomatik</label> <label class="mut"><input type="checkbox" id="nmRpMd"'+(s.attach_md?' checked':'')+'> .md eki</label> <label class="mut"><input type="checkbox" id="nmRpJs"'+(s.attach_json?' checked':'')+'> .json eki</label> <label class="mut"><input type="checkbox" id="nmRpGpt"'+(s.attach_chatgpt?' checked':'')+'> ChatGPT şablonu eki</label></span></div>'+
    '<div style="margin:8px 0"><button class="btn" onclick="nmRapSave()">Ayarları kaydet</button></div>'+
    '<div class="togglerow"><span>Uygulama şifresi</span><span>'+(ap.stored?'<span class="pill ok">KAYITLI · '+esc(ap.masked)+'</span>':'<span class="pill off">YOK</span>')+
      ' <input id="nmRpPw" type="password" autocomplete="off" placeholder="16 harf" style="width:150px"> <button class="btn ghost" onclick="nmRapPw(false)">Kaydet</button>'+(ap.stored?' <button class="btn ghost" onclick="nmRapPw(true)">Sil</button>':'')+'</span></div>'+
    (ap.persistent_available===false?'<p class="mut" style="font-size:11px;color:var(--bad)">Güvenli saklama yok: '+esc(ap.persistent_reason)+'</p>':'')+
    '<div class="togglerow"><span>Son SMTP testi</span><span class="mut">'+(s.last_test?(s.last_test.ok?'başarılı':'hata: '+esc(s.last_test.message))+' · '+when(s.last_test.at_ms):'—')+'</span></div>'+
    '<h4 style="margin:12px 0 4px">Elle rapor üret</h4><div><input id="nmRpDay" type="date" value="'+yd+'"> <button class="btn ghost" onclick="nmRapGen()">Üret (yeni sürüm)</button> <span class="mut" style="font-size:11px">zamanlayıcı: bildirim süreci '+(v.process&&v.process.pid_file?'çalışıyor':'— görünmüyor (bekçi başlatır)')+'</span></div>'+
    '<h4 style="margin:12px 0 4px">ChatGPT günlük yorum şablonu (N7-03)</h4><p class="mut" style="font-size:11.5px">Sabit şemayı ChatGPT\'ye bir kez yapıştır; sonra her gün yalnız günlük bloğu gönder (rapor satırındaki ChatGPT düğmesi). Yalnız metin; hiçbir ayarı değiştirmez.</p><div><button class="btn ghost" onclick="nmRapGpt(\'\')">Sabit şema + en yeni rapor</button></div>'+
    '<div id="nmRpMsg"></div></div><div class="panel" id="nmRapPrev" style="display:none"></div>';
  el.appendChild(box);
};
function rpMsg(r,what){ const m=document.getElementById('nmRpMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">'+what+': tamam</div>':'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>'; return r.ok; }
window.nmRapSave=async()=>{ const b={smtp_host:document.getElementById('nmRpHost').value.trim(),smtp_port:Number(document.getElementById('nmRpPort').value),
  daily_time:document.getElementById('nmRpTime').value.trim(),email_enabled:document.getElementById('nmRpOn').value==='true',
  auto_send:document.getElementById('nmRpAuto').checked,attach_md:document.getElementById('nmRpMd').checked,attach_json:document.getElementById('nmRpJs').checked,attach_chatgpt:document.getElementById('nmRpGpt').checked};
  const f=document.getElementById('nmRpFrom').value.trim(), t=document.getElementById('nmRpTo').value.trim(); if(f) b.sender=f; if(t) b.recipient=t;
  if(!confirm('Rapor e-posta ayarları kaydedilsin mi?'+(b.email_enabled?' (gönderim AÇIK)':''))) return;
  const r=await postJSON('/api/reports/settings',b); if(rpMsg(r,'Ayarlar')) renderRaporReal(); };
window.nmRapPw=async(forget)=>{ const i=document.getElementById('nmRpPw'); const v=i?i.value:''; if(i) i.value='';
  if(!confirm(forget?'Kayıtlı uygulama şifresi silinsin mi (gönderim kapanır)?':'Uygulama şifresi bu bilgisayara şifreli kaydedilsin mi?')) return;
  const r=await postJSON('/api/reports/password',forget?{forget:true}:{password:v}); if(rpMsg(r,forget?'Şifre silindi':'Şifre')) renderRaporReal(); };
window.nmRapGen=async()=>{ const d=document.getElementById('nmRpDay').value; const r=await postJSON('/api/reports/generate',{day:d});
  if(rpMsg(r,'Rapor üretildi '+((r.data&&r.data.report_id)||''))){ await renderRaporReal(); nmRapView(r.data.report_id); } };
window.nmRapView=async(id)=>{ const v=await fetchJSON('/api/reports/item?id='+encodeURIComponent(id)); const p=document.getElementById('nmRapPrev'); if(!p) return;
  p.style.display=''; p.innerHTML='<h3>'+esc(id)+' <button class="chip2" onclick="this.closest(\'.panel\').style.display=\'none\'">Kapat</button></h3>'+
    (v?'<pre style="white-space:pre-wrap;font-size:11.5px;max-height:520px;overflow:auto">'+esc(v.markdown)+'</pre>':'<p class="mut">VERİ YOK</p>'); p.scrollIntoView({behavior:'smooth'}); };
window.nmRapGpt=async(id)=>{ const v=await fetchJSON('/api/reports/chatgpt'+(id?'?id='+encodeURIComponent(id):'')); const p=document.getElementById('nmRapPrev'); if(!p) return;
  p.style.display=''; window.NM_GPT=v;
  p.innerHTML='<h3>ChatGPT şablonu '+esc((v&&v.version)||'')+' · '+esc((v&&v.period_key)||'rapor yok')+' <button class="chip2" onclick="this.closest(\'.panel\').style.display=\'none\'">Kapat</button></h3>'+
    (v?'<h4>Sabit şema (bir kez) <button class="chip2" onclick="nmCopy(window.NM_GPT.fixed)">Kopyala</button></h4><pre style="white-space:pre-wrap;font-size:11.5px;max-height:300px;overflow:auto">'+esc(v.fixed)+'</pre>'+
      '<h4>Günlük blok <button class="chip2" onclick="nmCopy(window.NM_GPT.daily||\'\')">Kopyala</button></h4>'+(v.daily?'<pre style="white-space:pre-wrap;font-size:11.5px;max-height:300px;overflow:auto">'+esc(v.daily)+'</pre>':'<p class="mut">VERİ YOK — önce rapor üret</p>'):'<p class="mut">VERİ YOK</p>');
  p.scrollIntoView({behavior:'smooth'}); };
window.nmCopy=async(t)=>{ try{ await navigator.clipboard.writeText(t); }catch(_){ const a=document.createElement('textarea'); a.value=t; document.body.appendChild(a); a.select(); try{document.execCommand('copy');}catch(__){} a.remove(); } };
/* İstatistik Kütüphanesi (RES · UI-13): statlib SM01–SM35 gerçek yapılandırma + gerçek mumlarda gözlem çıktısı */
const ST_PILL={MATHEMATICALLY_VALIDATED:'ok',NOT_IMPLEMENTED:'off',READY:'ok',DISABLED:'off',ERROR:'bad',DEGRADED:'warn',INSUFFICIENT_SAMPLE:'warn',
  NOT_EVALUATED:'off',OOS_VALIDATED:'ok',OOS_FAILED:'bad'};
const stp=s=>'<span class="pill '+(ST_PILL[s]||'off')+'">'+esc(s||'—')+'</span>';
function stShort(o){ if(!o) return '—'; if(o.status&&o.status!=='OK'&&!o.result) return esc(o.status)+(o.input?' · girdi: '+esc(o.input):'');
  const r=o.result||{}; const keys=Object.keys(r).filter(k=>!['model_id','model_version','config_hash','mode','latency_ms','status','n'].includes(k)).slice(0,4);
  return esc(o.input||'')+': '+keys.map(k=>{ const v=r[k]; const t=(v&&typeof v==='object')?(v.son!==undefined?v.son:JSON.stringify(v).slice(0,40)):v;
    return '<b>'+esc(k)+'</b> '+esc(typeof t==='number'?Number(t).toPrecision(4):t); }).join(' · '); }
window.NM_ST=null;
window.renderLibList=async function(){
  const sec=document.getElementById('scr-istatistik'); if(!sec) return;
  const v=await fetchJSON('/api/stats/models'); window.NM_ST=v;
  if(!v){ sec.innerHTML='<h2 style="font-size:22px">İstatistik Kütüphanesi</h2><p class="mut">VERİ YOK — /api/stats/models okunamadı</p>'; return; }
  const sm=v.summary||{}, ob=v.observe||{}, om=ob.models||{};
  const cats=['Tümü'].concat(v.categories||[]), f=window.NM_ST_F||'Tümü';
  const rows=(v.models||[]).filter(m=>f==='Tümü'||(m.category||[]).includes(f));
  let h='<div style="margin-bottom:14px"><p class="hello" style="font-size:20px">İstatistik Kütüphanesi <span class="livetag">CANLI</span></p><p class="sub">'+esc(v.library_version)+' · '+esc(v.policy)+'</p></div>'+
    '<div class="grid4"><div class="card"><div class="lbl">Model</div><div class="val">'+esc(sm.total)+'</div><div class="ctx">uygulanmış '+esc(sm.implemented)+'</div></div>'+
    '<div class="card"><div class="lbl">Çalışan (gözlem)</div><div class="val">'+esc(sm.running)+'</div><div class="ctx">açık '+esc(sm.enabled)+' · global '+(v.global_enabled?'AÇIK':'KAPALI')+'</div></div>'+
    '<div class="card"><div class="lbl">Matematik doğrulamalı</div><div class="val">'+esc(sm.mathematically_validated)+'</div><div class="ctx">birim testleri</div></div>'+
    '<div class="card"><div class="lbl">Ekonomik doğrulanmış</div><div class="val">'+esc(sm.validated)+'</div><div class="ctx">OOS kanıtı olmadan karar yok</div></div></div>'+
    '<div class="panel"><div class="togglerow"><span>Global anahtar (gözlem koşusu)</span><span><select id="nmStG"><option value="true"'+(v.global_enabled?' selected':'')+'>açık</option><option value="false"'+(v.global_enabled?'':' selected')+'>kapalı</option></select> <button class="btn ghost" onclick="nmStGlobal()">Kaydet</button> <button class="btn ghost" onclick="nmStObs()">Şimdi hesapla</button></span></div>'+
    '<p class="mut" style="font-size:11.5px">'+esc(v.note)+' Son gözlem: '+when(ob.at_ms)+(ob.source?' · '+esc(ob.source):'')+(v.observe_error?' · <span style="color:var(--bad)">'+esc(v.observe_error)+'</span>':'')+(v.load_error?' · ayar hatası: '+esc(v.load_error):'')+'</p>'+
    '<div style="display:flex;gap:6px;flex-wrap:wrap">'+cats.map(c=>'<button class="chip2'+(c===f?' on':'')+'" onclick="window.NM_ST_F=\''+esc(c)+'\';renderLibList()">'+esc(c)+'</button>').join('')+'</div><div id="nmStMsg"></div></div>'+
    '<div class="panel"><div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px;min-width:900px"><thead><tr><th>Model</th><th>Uygulama</th><th>Sağlık</th><th>Ekonomik</th><th>Mod</th><th>Son gerçek çıktı</th><th></th></tr></thead><tbody>'+
    rows.map(m=>{ const ni=m.implementation_status==='NOT_IMPLEMENTED';
      return '<tr><td><b>'+esc(m.model_id)+'</b> '+esc(m.model_name)+'<div class="mut" style="font-size:10.5px">'+esc((m.category||[]).join(', '))+' · '+esc(m.interpretation||'')+'</div></td><td>'+stp(m.implementation_status)+'</td><td>'+stp(m.health_status)+(m.calls?'<div class="mut" style="font-size:10px">'+m.calls+' çağrı · '+(m.avg_latency_ms!=null?Number(m.avg_latency_ms).toFixed(1)+' ms':'')+'</div>':'')+'</td><td>'+stp(m.economic_validation)+'</td>'+
        '<td>'+(ni?'—':'<select class="nmStMode" data-id="'+esc(m.model_id)+'">'+['OFF','OBSERVE','SHADOW'].map(x=>'<option'+(x===m.execution_mode?' selected':'')+'>'+x+'</option>').join('')+'</select>')+'</td>'+
        '<td style="max-width:360px">'+stShort(om[m.model_id])+'</td><td>'+(ni?'':'<button class="chip2" onclick="nmStTest(\''+esc(m.model_id)+'\')">Test (sentetik)</button>')+'</td></tr>'; }).join('')+
    '</tbody></table></div><div style="margin-top:8px"><button class="btn" onclick="nmStModes()">Mod değişikliklerini kaydet</button> <span class="mut" style="font-size:11px">ACTIVE yok: hiçbir model doğrulanmadı. Bağımlılıklar (ör. SM02→SM01) birlikte açılmalı.</span></div></div>'+
    '<div class="panel" id="nmStOut" style="display:none"></div>';
  const bv=v.backtest_validation||{};
  if(Object.keys(bv).length) h+='<div class="panel"><h3>SM31 DSR / SM32 PBO · Otomatik Backtest koşularından (gerçek)</h3>'+Object.entries(bv).map(([sid,x])=>'<div class="togglerow"><span>'+esc(sid)+' <span class="mut">'+esc(x.created_utc||'')+'</span></span><span class="num">DSR '+fmt(x.dsr,3)+' · PBO '+fmt(x.pbo,3)+'</span></div>').join('')+'</div>';
  sec.innerHTML=h;
};
async function stPost(url,body,what){ const r=await postJSON(url,body); const m=document.getElementById('nmStMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">'+what+': tamam</div>':'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>'; return r; }
window.nmStGlobal=async()=>{ const on=document.getElementById('nmStG').value==='true'; if(!confirm('İstatistik global anahtarı '+(on?'AÇILSIN':'KAPANSIN')+' mı? (gözlem; karara etkisi yok)')) return;
  const r=await stPost('/api/stats/models',{global_enabled:on,confirm:true},'Global anahtar'); if(r.ok) renderLibList(); };
window.nmStModes=async()=>{ const models={}; (window.NM_ST.models||[]).forEach(m=>{ const s=document.querySelector('.nmStMode[data-id="'+m.model_id+'"]');
    if(s&&s.value!==m.execution_mode) models[m.model_id]=s.value==='OFF'?{enabled:false}:{enabled:true,mode:s.value}; });
  if(!Object.keys(models).length){ stPost('/api/stats/models',{confirm:false},'Değişiklik yok'); return; }
  if(!confirm(Object.keys(models).length+' modelin modu kaydedilsin mi?')) return;
  const r=await stPost('/api/stats/models',{models,confirm:true},'Modlar'); if(r.ok) renderLibList(); };
window.nmStObs=async()=>{ const r=await stPost('/api/stats/observe',{},'Gözlem koşusu'); if(r.ok) setTimeout(renderLibList,200); };
window.nmStTest=async(id)=>{ const r=await postJSON('/api/stats/test',{model_id:id}); const o=document.getElementById('nmStOut'); if(!o) return;
  o.style.display=''; o.innerHTML='<h3>'+esc(id)+' · matematik testi <button class="chip2" onclick="this.closest(\'.panel\').style.display=\'none\'">Kapat</button></h3>'+
    (r.ok?'<p class="mut" style="font-size:11.5px">'+esc(r.data.data)+'</p><pre style="white-space:pre-wrap;font-size:11px;max-height:360px;overflow:auto">'+esc(JSON.stringify(r.data.result,null,1)).slice(0,6000)+'</pre>':'<p class="mut">'+esc((r.data&&r.data.error)||'hata')+'</p>');
  o.scrollIntoView({behavior:'smooth'}); };

/* ---------------- Ana Sayfa alt sayfaları (UI-17): gerçek işlemlerle ---------------- */
let REAL_TRADES_VIEW=null;
async function realTradesView(){
  const [c,risk]=await Promise.all([getClosedTradesReal(),getRiskPanelReal()]);
  if(!c||!c.ok) return null;
  const r1=riskUsdtPerTrade(risk);
  const list=c.trades.filter(t=>t.realized_usdt!=null).sort((a,b)=>(a.exit_ms||0)-(b.exit_ms||0));
  const lev=risk&&risk.limit_settings&&risk.limit_settings.effective?risk.limit_settings.effective.leverage:null;
  const start=(risk&&risk.equity!=null)?risk.equity-list.reduce((s,t)=>s+t.realized_usdt,0):0;
  let bal=start;
  return list.map(t=>{ bal+=t.realized_usdt; const en=istDate(t.entry_ms), ex=istDate(t.exit_ms||t.entry_ms);
    const rr=t.risk_usdt?t.realized_usdt/t.risk_usdt:(r1?t.realized_usdt/r1:0);
    return {id:t.trade_id,date:ex.date,tin:en.hm,tout:ex.hm,sym:t.symbol,side:t.direction==='LONG'?'Long':'Short',
      stratCode:(t.strategy_id||'—').slice(0,3),stratName:t.strategy_id||'—',stratVer:'—',entry:t.entry_price,exit:t.exit_price,
      stop:t.stop,target:t.target,qty:t.entry_qty,lev:lev,r:+rr.toFixed(3),usd:t.realized_usdt,fee:t.fees_usdt||0,
      balance:+bal.toFixed(2),result:t.realized_usdt>0?'WIN':'LOSS'}; });
}
function scrub(secId){                       // örnek etiketlerini ve örnek cümlelerini kaldır
  const s=document.getElementById(secId); if(!s) return;
  s.querySelectorAll('.tag').forEach(t=>{ if(/ÖRNEK/.test(t.textContent)){ t.textContent='CANLI'; t.className='livetag'; } });
  s.querySelectorAll('p,div.mut,span.mut').forEach(p=>{ if(p.children.length===0 && /örnek veri|örnek işlem|gerçek sistemde/i.test(p.textContent))
    p.textContent='Gerçek kapanmış işlemlerden (BINANCE DEMO); az örnekte istatistiksel yorum yapılmaz.'; });
  s.querySelectorAll('button').forEach(b=>{ if(/Chart Library/.test(b.textContent)){ b.dataset.nmNote='grafik kitaplığı modalı'; } });
}
function withRealTrades(fn,secId){
  return async function(){
    const sec=document.getElementById(secId);
    const v=await realTradesView();
    if(!v||!v.length){
      if(sec){ let box=sec.querySelector('.nm-empty'); if(!box){ box=document.createElement('div'); box.className='nm-empty'; sec.prepend(box); }
        box.innerHTML='<div class="callout" style="margin-bottom:12px">'+(v?'Henüz kapanmış gerçek işlem yok — grafikler işlem oldukça dolar.':'VERİ YOK — /api/trades\'e ulaşılamadı.')+'</div>';
        [...sec.children].forEach(ch=>{ if(!ch.classList.contains('nm-empty')&&!ch.matches('p.hello,p.sub')) ch.style.display='none'; }); }
      return;
    }
    if(sec){ const e=sec.querySelector('.nm-empty'); if(e) e.remove(); [...sec.children].forEach(ch=>ch.style.display=''); }
    TRADES.splice(0,TRADES.length,...v); REAL_TRADES_VIEW=v;
    try{ fn(); }catch(e){ console.error(e); }
    scrub(secId); applyMode();
  };
}
window.renderEqEdge=withRealTrades(O.renderEqEdge,'scr-eq-edge');
window.renderSeason=withRealTrades(O.renderSeason,'scr-season');
window.renderFees=withRealTrades(O.renderFees,'scr-fees');
window.renderDashTiming=withRealTrades(O.renderDashTiming,'scr-dash-timing');

/* Performans › Timing: 'Haber Penceresi İçi/Dışı' haber etiketlemesi bekliyor */
window.renderPerfTimingReal=async function(){
  await O.renderPerfTimingReal();
  const s=document.getElementById('scr-perf-timing'); if(!s) return;
  s.querySelectorAll('.panel').forEach(p=>{ if(/Haber Penceresi/i.test(p.textContent)&&!p.classList.contains('nm-pending'))
    p.outerHTML='<div class="panel" id="nmNewsWin"><h3>Haber Penceresi İçi / Dışı <span class="livetag">CANLI</span></h3><p class="mut">Yükleniyor…</p></div>'; });
  const box=document.getElementById('nmNewsWin'); if(!box) return;
  const w=await fetchJSON('/api/news/window-perf');
  const r=(k,l)=>{ const x=(w||{})[k]||{}; return '<div class="togglerow"><span>'+l+'</span><span class="num">'+(x.trades||0)+' işlem · net '+fmt(x.net_usdt)+' · kazanma '+(x.win_rate==null?'—':Math.round(x.win_rate*100)+'%')+'</span></div>'; };
  box.innerHTML='<h3>Haber Penceresi İçi / Dışı <span class="livetag">CANLI</span></h3>'+(w?r('INSIDE','Pencere içi (kapı WAIT/HALTED)')+r('OUTSIDE','Pencere dışı')+r('UNKNOWN','Kapı kaydı yok')+
    '<p class="mut" style="font-size:11px">'+esc(w.note)+'</p>':'<p class="mut">VERİ YOK</p>');
};

/* Haberler: oturum saati + performansı gerçek; haber kapısı (N4-09) gerçek; haber kaynakları NEWS fazında */
window.renderNews=async function(){
  if(SESS_REAL_LOADED) renderSessionPerfReal(); else loadSessionPerfReal();
  const sub=document.querySelector('#scr-haberler p.sub'); if(sub) sub.innerHTML='Oturum saati, oturum performansı, haber kapısı (EVENT_GATED_V1) ve Haber Actor olayları gerçek';
  let cal=document.querySelector('#scr-haberler .newscal')||document.getElementById('nmNewsGate');
  if(!cal) return;
  if(cal.id!=='nmNewsGate'){ const d=document.createElement('div'); d.id='nmNewsGate'; d.className='panel'; cal.replaceWith(d); cal=d; }
  const n=await fetchJSON('/api/news/summary');
  if(!n){ cal.innerHTML='<h3>Haber kapısı</h3><p class="mut">VERİ YOK</p>'; return; }
  const sel='<select id="nmNgMode" style="border:1px solid var(--line);border-radius:8px;padding:6px;background:var(--panel2);color:var(--ink)">'+n.modes.map(m=>'<option'+(m===n.mode?' selected':'')+'>'+m+'</option>').join('')+'</select>';
  const wins=(n.windows||[]).map(w=>'<tr><td>'+esc(w.topic)+'</td><td>'+when(w.event_time_ms)+'</td><td>'+when(w.wait_start_ms)+' → '+when(w.release_at_ms)+(w.end_is_assumed?' (süre varsayım)':'')+'</td><td>'+(w.active?'<span class="pill warn">AKTİF</span>':'—')+'</td><td class="mut">'+esc(w.source)+'</td></tr>').join('');
  const chk=(n.recent_checks||[]).slice(0,15).map(r=>'<tr><td>'+when(r.at_ms)+'</td><td>'+esc(r.s)+' '+esc(r.side)+'</td><td>'+esc(r.src||'')+'</td><td>'+esc(r.policy_mode)+'</td><td>'+(r.block?'<span class="pill '+(r.effective?'bad':'warn')+'">'+esc(r.block)+(r.effective?'':' (gölge)')+'</span>':'—')+'</td><td class="mut">'+esc((r.reasons||[]).join(', '))+'</td></tr>').join('');
  const en=n.entry||{};
  const enBox=en.durum==='ENGELLI'
    ? '<div class="callout" style="color:var(--bad);border-color:var(--bad)"><b>KAPI AÇIK — YENİ GİRİŞ AÇILMIYOR.</b> '+
      esc(en.neden||'')+'<br><span class="mut" style="font-size:11.5px">Kapsam: '+esc(en.kapsam||'—')+
      ' · politika: '+esc(en.policy_mode||'—')+(((en.gerekceler||[]).length)?' · gerekçe: '+esc(en.gerekceler.join(', ')):'')+
      '<br>Haber süreci koşmuyorsa ya da zorunlu kaynaklar bayatsa kapsam bilinmez; kapı bunu "haber yok" saymaz ve '+
      'yeni girişi bekletir. Çözüm: haber sürecini çalıştırın ve kaynaklar HEALTHY olsun, ya da modu SHADOW yapın.'+
      '</span></div>'
    : en.durum==='ACIK'
      ? '<div class="callout" style="color:var(--good)">Kapı AÇIK · yeni giriş serbest <span class="mut" style="font-size:11.5px">(kapsam: '+esc(en.kapsam||'—')+')</span></div>'
      : en.durum==='ETKISIZ'
        ? '<div class="callout"><span class="mut">'+esc(en.neden||'')+(en.engellerdi?' · <b>şu an açık olsaydı yeni giriş durmuş olurdu</b> (kapsam: '+esc(en.kapsam||'—')+')':' · şu an engel yok')+'</span></div>'
        : (en.neden?'<div class="callout"><span class="mut">Giriş durumu bilinmiyor: '+esc(en.neden)+'</span></div>':'');
  cal.innerHTML='<h3>Haber Kapısı · EVENT_GATED_V1 <span class="livetag">CANLI</span></h3>'+
    enBox+
    '<p class="mut" style="font-size:12px">'+esc(n.note)+'</p>'+
    '<div class="togglerow"><span>Mod</span><span>'+sel+' <button class="btn" onclick="nmNgSave()">Kaydet</button></span></div>'+
    '<div class="togglerow"><span>Kaynak kesilirse takvim önbelleğiyle devam</span><span>'+
      '<label class="mut" style="font-size:12px"><input type="checkbox" id="nmNgFb"'+((n.params||{}).coverage_calendar_fallback?' checked':'')+'> açık</label>'+
      ' <input id="nmNgAge" value="'+esc(String((n.params||{}).calendar_max_age_h??168))+'" style="width:62px" title="takvim önbelleği en fazla kaç saat eski olabilir">'+
      ' <span class="mut" style="font-size:11.5px">saat</span> <button class="btn ghost" onclick="nmNgFallback()">Kaydet</button></span></div>'+
    '<p class="mut" style="font-size:11.5px;margin:2px 0 8px">Kapalıyken: zorunlu kaynak düşerse yeni giriş bekler ("haber yok" bilinmiyor demektir). Açıkken: takvim önbelleği taze olduğu sürece bilinen olay pencereleriyle devam eder; önbellek bayatlarsa yeni giriş yine durur. Stop ve çıkış hiçbir durumda engellenmez.</p>'+
    '<div class="togglerow"><span>Haber kaynağı</span><span class="mut">'+esc(n.news_source)+(n.sources_enabled?' · sağlıklı '+esc(n.sources_healthy)+'/'+esc(n.sources_enabled)+((n.sources_failing||[]).length?' · başarısız: '+esc(n.sources_failing.join(', ')):''):'')+' <a href="#" onclick="goNav(\'ayarlar\');return false">ayar ›</a></span></div>'+
    (n.settings_error?'<div class="callout" style="color:var(--bad)">Ayar hatası: '+esc(n.settings_error)+' (varsayılan SHADOW uygulanıyor)</div>':'')+
    '<div id="nmNewsDedup" class="mut" style="font-size:11.5px;margin:8px 0"></div>'+
    '<h4 style="margin:12px 0 4px">Takvim bekleme pencereleri</h4>'+(wins?'<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Konu</th><th>Olay</th><th>Bekleme</th><th></th><th>Kaynak</th></tr></thead><tbody>'+wins+'</tbody></table></div>':'<p class="mut" style="font-size:12px">Bilinen takvim penceresi yok (kaynaklı saat eklenebilir; uydurma saat yazılmaz).</p>')+
    '<details style="margin-top:8px"><summary class="mut" style="cursor:pointer;font-size:12px">Kaynaklı takvim penceresi ekle</summary>'+
    '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px"><select id="nmNgTopic">'+((n.params&&n.params.scheduled_topics)||['fomc_decision','fomc_press','cpi','empsit']).map(t=>'<option>'+esc(t)+'</option>').join('')+'</select>'+
    '<input id="nmNgStart" placeholder="başlangıç UTC 2026-01-28T19:00:00Z" style="width:230px"><input id="nmNgSrc" placeholder="kaynak bağlantısı (zorunlu)" style="width:260px">'+
    '<button class="btn" onclick="nmNgAdd()">Ekle</button></div></details><div id="nmNgMsg" style="margin-top:6px"></div>'+
    '<h4 style="margin:12px 0 4px">Son kapı denetimleri</h4>'+(chk?'<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Zaman</th><th>Giriş</th><th>Strateji</th><th>Politika</th><th>Engel</th><th>Gerekçe</th></tr></thead><tbody>'+chk+'</tbody></table></div>':'<p class="mut" style="font-size:12px">Henüz giriş denetimi yok.</p>')+
    '<h4 style="margin:12px 0 4px">Son haber olayları (Haber Actor · gölge)</h4>'+((n.recent_events||[]).length?'<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Zaman</th><th>Tür</th><th>Etki</th><th>Doğrulama</th><th>Başlık</th><th>Sembol</th></tr></thead><tbody>'+
      n.recent_events.map(e=>'<tr><td>'+when(e.calendar?e.event_time_ms:e.available_at_ms)+(e.calendar?' <span class="pill off">takvim</span>':'')+'</td><td>'+esc(e.type)+'</td><td>'+esc(e.impact)+'</td><td>'+esc(e.verification)+'</td><td>'+(e.url?'<a href="'+esc(e.url)+'" target="_blank" rel="noopener">'+esc(e.title||e.summary_tr||'—')+'</a>':esc(e.title||e.summary_tr||'—'))+(e.history_load?' <span class="mut">(geçmiş)</span>':'')+'</td><td class="mut">'+esc((e.symbols||[]).join(', ')||'—')+'</td></tr>').join('')+'</tbody></table></div>':'<p class="mut" style="font-size:12px">'+(n.actor_enabled?'Henüz olay yok.':'Haber Actor KAPALI (Ayarlar › Bağlantılar › Haber Kaynakları).')+'</p>');
  window.NM_NEWS=n;
  nmNewsDedupRender();                 // gölge tekrar sayımı ayrı uçtan
};
async function ngPost(body,what){
  if(!confirm(what+' GERÇEKTEN kaydedilsin mi?')) return;
  const r=await postJSON('/api/news/gate',{...body,confirm:true});
  await renderNews(); const m=document.getElementById('nmNgMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">'+what+' kaydedildi.</div>':'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>';
}
window.nmNgSave=()=>{ const m=document.getElementById('nmNgMode').value;
  const en=(window.NM_NEWS||{}).entry||{};
  // ON'a alırken kapsam zaten bozuksa: kaydetmeden önce sonucu açıkça söyle (sıfır işlem sürpriz olmasın).
  if(m==='ON'&&(en.engellerdi||en.durum==='ENGELLI')){
    if(!confirm('DİKKAT: haber kapsamı şu an eksik/bayat. Kapıyı ON yaparsan YENİ GİRİŞ AÇILMAZ '+
      '(stop, çıkış ve kapanış engellenmez). Önce haber sürecinin çalıştığından ve kaynakların HEALTHY '+
      'olduğundan emin olmak istemez misin?\n\nYine de ON yapılsın mı?')) return;
  }
  ngPost({mode:m},'Haber kapısı modu ('+m+')'); };
window.nmNgFallback=()=>{ const n=window.NM_NEWS||{}; const p=JSON.parse(JSON.stringify(n.params||{}));
  const h=parseInt(document.getElementById('nmNgAge').value,10);
  if(!(h>0)){ alert('Takvim önbelleği yaşı saat olarak pozitif bir sayı olmalı'); return; }
  p.coverage_calendar_fallback=document.getElementById('nmNgFb').checked; p.calendar_max_age_h=h;
  ngPost({params:p}, 'Takvim önbelleği yedeği ('+(p.coverage_calendar_fallback?'açık':'kapalı')+', '+h+' saat)'); };
window.nmNgAdd=()=>{ const n=window.NM_NEWS||{}; const p=JSON.parse(JSON.stringify(n.params||{}));
  p.scheduled_overrides=(p.scheduled_overrides||[]).concat([{topic:document.getElementById('nmNgTopic').value,start_utc:document.getElementById('nmNgStart').value.trim(),
    end_utc:null,known_from_utc:new Date().toISOString().replace(/\.\d+Z$/,'Z'),source_url:document.getElementById('nmNgSrc').value.trim()}]);
  ngPost({params:p},'Takvim penceresi'); };

/* Bildirimler: sağlık tabanlı uyarılar gerçek; kanal/olay tercihleri BEKLİYOR (N7-01 + REP-005) */
window.renderBildirimler=async function(){
  const sec=document.getElementById('scr-bildirimler'); if(!sec) return;
  sec.innerHTML='<h2 style="font-size:22px;margin:0">Bildirimler</h2><p class="mut" style="font-size:12.5px;margin:4px 0 16px">Sağlık tabanlı uyarılar ve Telegram gönderimi gerçek</p>'+
    '<div class="panel" style="margin-bottom:14px"><h3 style="margin-bottom:8px">Gerçek Uyarılar · Sağlık Tabanlı <span class="livetag">CANLI</span></h3><div id="bildHealthReal"><p class="mut" style="font-size:12.5px">Yükleniyor…</p></div></div>'+
    '<div class="panel" id="nmTg" style="margin-bottom:14px"><h3>Telegram kanalı, olay tercihleri <span class="livetag">CANLI</span></h3><p class="mut">Yükleniyor…</p></div>'+
    '<div class="panel" id="nmDrift" style="margin-bottom:14px"><h3>Onay adayı / drift uyarıları</h3><p class="mut">Yükleniyor…</p></div>';
  nmDriftRender();
  if(typeof renderBildHealthReal==='function') renderBildHealthReal();
  const n=await fetchJSON('/api/notify'), box=document.getElementById('nmTg'); if(!box) return;
  if(!n){ box.innerHTML='<h3>Telegram</h3><p class="mut">VERİ YOK</p>'; return; }
  const st=n.settings||{}, cats=st.categories||{};
  box.innerHTML='<h3>Telegram kanalı, olay tercihleri <span class="livetag">CANLI</span></h3>'+
    '<p class="mut" style="font-size:11.5px">Yalnız gönderim (bot komut okumaz). Bildirim süreci bekçiyle çalışır; bot kilitlense de "bot yanıt vermiyor" uyarısı gelir. Token yalnız bu bilgisayardan girilir, DPAPI ile saklanır.</p>'+
    '<div class="togglerow"><span>Bot token</span><span>'+(n.token.stored?'<span class="pill ok">KAYITLI · '+esc(n.token.masked)+'</span>':'<span class="pill off">YOK</span>')+' <input id="nmTgTok" type="password" autocomplete="off" placeholder="123456:ABC…" style="width:170px"> <button class="btn ghost" onclick="nmTgTok()">Kaydet</button></span></div>'+
    '<div class="togglerow"><span>Sohbet</span><span>'+(st.chat_id?esc(st.chat_label||'')+' ('+esc(st.chat_id)+')':'seçilmedi')+' <button class="btn ghost" onclick="nmTgChats()">Sohbet bul</button></span></div><div id="nmTgChats"></div>'+
    '<div class="togglerow"><span>Gönderim</span><span><select id="nmTgOn"><option value="true"'+(st.enabled?' selected':'')+'>açık</option><option value="false"'+(st.enabled?'':' selected')+'>kapalı</option></select></span></div>'+
    Object.entries(n.categories||{}).map(([k,l])=>'<div class="togglerow"><span>'+esc(l)+'</span><span><input type="checkbox" class="nmTgCat" data-k="'+k+'"'+(cats[k]?' checked':'')+'></span></div>').join('')+
    '<div style="margin-top:8px"><button class="btn" onclick="nmTgSave()">Tercihleri kaydet</button> <button class="btn ghost" onclick="nmTgTest()">Test mesajı</button></div>'+
    '<p class="mut" style="font-size:11px;margin-top:6px">Gönderilen: '+esc(n.sent)+' · kuyruk: '+((n.queue||[]).length)+(n.last_error?' · son hata: '+esc(n.last_error):'')+'</p><div id="nmTgMsg"></div>';
};
async function nmDriftRender(){
  const box=document.getElementById('nmDrift'); if(!box) return;
  const d=await fetchJSON('/api/drift');
  if(!d){ box.innerHTML='<h3>Onay adayı / drift uyarıları</h3><p class="mut">VERİ YOK — /api/drift okunamadı</p>'; return; }
  const sp=s=>'<span class="pill '+({OK:'ok',DRIFT:'bad',UNRATED:'off'}[s]||'off')+'">'+esc(s)+'</span>';
  box.innerHTML='<h3>Onay adayı / drift uyarıları <span class="livetag">CANLI</span></h3><p class="mut" style="font-size:11.5px">'+esc(d.note)+' Telegram: "Onay adayı / sapma" kategorisi (yeni olay bir kez). Pencere '+d.window_days+' gün · hesap '+when(d.at_ms)+'</p>'+
    '<h4 style="margin:8px 0 4px">Onay adayları ('+(d.candidates||[]).length+')</h4>'+((d.candidates||[]).length?d.candidates.map(c=>'<div class="togglerow"><span><b>'+esc(c.strategy_id)+' v'+esc(c.version)+'</b> · '+when(c.at_ms)+' · '+esc(Object.entries(c.diff||{}).map(([k,ab])=>k+' '+ab[0]+'→'+ab[1]).join(', '))+'</span><span>OOS net % '+fmt(c.oos_net_pct)+' · olgunluk '+esc(c.maturity||'—')+' <button class="btn ghost" onclick="goNav(\'backtest-auto\')">İncele ›</button></span></div>').join(''):'<p class="mut" style="font-size:12px">Onay bekleyen sürüm yok.</p>')+
    '<h4 style="margin:10px 0 4px">Sapma uyarıları ('+(d.alerts||[]).length+')</h4>'+((d.alerts||[]).length?d.alerts.map(a=>'<div class="togglerow"><span><b>'+esc(a.strategy_id)+'</b> · '+esc(a.code)+'</span><span class="mut">'+esc(a.detail)+' · referans: '+esc(a.ref_source||'—')+'</span></div>').join(''):'<p class="mut" style="font-size:12px">Sapma uyarısı yok.</p>')+
    '<h4 style="margin:10px 0 4px">Strateji karşılaştırması (canlı 30g ↔ referans OOS)</h4><div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Strateji</th><th>Durum</th><th>Canlı işlem</th><th>Canlı isabet / PF</th><th>Referans isabet / PF</th><th>Referans</th></tr></thead><tbody>'+
    (d.strategies||[]).map(r=>'<tr><td>'+esc(r.strategy_id)+'</td><td>'+sp(r.status)+(r.reason?' <span class="mut">'+esc(r.reason)+'</span>':'')+'</td><td>'+esc(r.live.n||0)+'</td><td>'+(r.live.hit_pct!=null?'%'+fmt(r.live.hit_pct,1):'—')+' / '+fmt(r.live.pf)+'</td><td>'+(r.ref?(r.ref.win_rate_pct!=null?'%'+fmt(r.ref.win_rate_pct,1):'—')+' / '+fmt(r.ref.pf):'—')+'</td><td class="mut">'+esc(r.ref_source||'—')+'</td></tr>').join('')+'</tbody></table></div>';
}
async function tgPost(url,body,what){ const r=await postJSON(url,body); const m=document.getElementById('nmTgMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">'+what+': tamam</div>':'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>'; return r; }
window.nmTgTok=async()=>{ const t=document.getElementById('nmTgTok'); const v=t.value; t.value=''; if(!confirm('Telegram token bu bilgisayara şifreli kaydedilsin mi?')) return; await tgPost('/api/notify/token',{token:v},'Token'); renderBildirimler(); };
window.nmTgChats=async()=>{ const r=await tgPost('/api/notify/chats',{},'Sohbet arama'); const o=document.getElementById('nmTgChats'); if(!o||!r.ok) return;
  const cs=r.data.chats||[]; o.innerHTML=cs.length?cs.map(c=>'<div class="togglerow"><span>'+esc(c.label)+' · '+esc(c.type)+'</span><span><button class="btn ghost" onclick="nmTgPick('+c.chat_id+',\''+esc(String(c.label||'')).replace(/'/g,'')+'\')">Seç</button></span></div>').join(''):'<p class="mut" style="font-size:12px">'+esc(r.data.note)+'</p>'; };
window.nmTgPick=async(id,l)=>{ await tgPost('/api/notify/settings',{chat_id:id,chat_label:l},'Sohbet'); renderBildirimler(); };
window.nmTgSave=async()=>{ const cats={}; document.querySelectorAll('.nmTgCat').forEach(c=>cats[c.dataset.k]=c.checked);
  if(!confirm('Bildirim tercihleri kaydedilsin mi?')) return; await tgPost('/api/notify/settings',{enabled:document.getElementById('nmTgOn').value==='true',categories:cats},'Tercihler'); };
window.nmTgTest=()=>tgPost('/api/notify/test',{},'Test mesajı');

/* Ayarlar: Backup / Appearance / Sistem tercihleri — UI-15 kapsamı onaylandı (25.12.2026), gerçek */
const LS={get(k,d){ try{ const v=localStorage.getItem('nm_'+k); return v==null?d:JSON.parse(v); }catch(e){ return d; } },
          set(k,v){ try{ localStorage.setItem('nm_'+k,JSON.stringify(v)); }catch(e){} }};
function applyLook(){
  const pal=LS.get('palette',null), acc=LS.get('accent',null);
  if(pal&&typeof AYAR_THEMES!=='undefined'){ const t=AYAR_THEMES.find(x=>x.id===pal);
    if(t){ document.documentElement.setAttribute('data-palette',pal); document.documentElement.setAttribute('data-theme',t.mode);
      if(window.AYAR) window.AYAR.palette=pal; } }
  if(acc) document.documentElement.style.setProperty('--acc',acc); else document.documentElement.style.removeProperty('--acc');
}
const _ads=window.ayarDefaultState; window.ayarDefaultState=function(){ const st=_ads(); st.palette=LS.get('palette',st.palette)||st.palette; return st; };
window.ayarSetTheme=function(id){ LS.set('palette',id); applyLook(); renderAyarlar(); };
window.nmSetAccent=function(c){ LS.set('accent',c||null); applyLook(); renderAyarlar(); };
window.ayarAppearance=function(){
  const base=O.ayarAppearance?O.ayarAppearance():'';
  const themes=base.split('<div class="panel"><h3 style="margin-bottom:6px">Arayüz ve hareket</h3>')[0]   // etkisi olmayan animasyon anahtarı çıkarıldı
    .replace('seçim bu oturum boyunca saklanır','seçim bu tarayıcıda saklanır');
  const acc=LS.get('accent',null);
  return themes+'<div class="panel"><h3 style="margin-bottom:6px">Vurgu rengi</h3>'+
    '<div class="bild-field"><div><div class="ttl">Vurgu (seçili düğme, çizgiler, bağlantılar)</div><div class="mut">Kazanç/kayıp renkleri değişmez</div></div>'+
    '<input type="color" id="nmAccent" value="'+(acc||getComputedStyle(document.documentElement).getPropertyValue('--acc').trim()||'#6f9bff')+'" onchange="nmSetAccent(this.value)" style="width:56px;height:34px;border:1px solid var(--line);border-radius:8px;background:var(--panel2)"></div>'+
    '<button class="btn ghost" onclick="nmSetAccent(null)">Temanın varsayılan rengine dön</button>'+
    '<div class="bild-field"><div><div class="ttl">Açık / koyu</div><div class="mut">Üst çubuktaki ◐ ile de değişir</div></div><button class="btn ghost" onclick="document.documentElement.setAttribute(\'data-theme\',document.documentElement.getAttribute(\'data-theme\')===\'dark\'?\'light\':\'dark\');renderAyarlar()">Değiştir</button></div></div>';
};
const REFRESH=[['Kapalı',0],['15 sn',15],['30 sn',30],['60 sn',60]];
let REFRESH_T=null;
function applyRefresh(){
  if(REFRESH_T){ clearInterval(REFRESH_T); REFRESH_T=null; }
  const sec=LS.get('refresh_s',0); if(!sec) return;
  REFRESH_T=setInterval(()=>{
    const a=document.querySelector('#side nav a.on'); const go=a&&a.dataset.go;
    if(!go||['ayarlar','risk','backtest-manuel'].includes(go)) return;          // düzenleme ekranları kendiliğinden yenilenmez
    if(document.activeElement&&/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
    if(document.querySelector('.modal.show')) return;
    clearCaches(); topbar(); a.click();
  },sec*1000);
}
window.nmSetRefresh=function(v){ LS.set('refresh_s',+v); applyRefresh(); renderAyarlar(); };
window.ayarSistem=function(){
  const cur=LS.get('refresh_s',0);
  return '<div class="panel" style="margin-bottom:14px"><h3 style="margin-bottom:10px">Sistem tercihleri</h3>'+
    '<div class="bild-field"><div><div class="ttl">Otomatik yenileme</div><div class="mut">Açık ekranın verisini bu aralıkla tazeler (Ayarlar, Risk ve Manuel Backtest düzenleme sırasında yenilenmez)</div></div>'+
    '<select id="nmRefresh" onchange="nmSetRefresh(this.value)" style="border:1px solid var(--line);border-radius:8px;padding:7px 10px;background:var(--panel2);color:var(--ink);font:inherit">'+
    REFRESH.map(o=>'<option value="'+o[1]+'"'+(o[1]===cur?' selected':'')+'>'+o[0]+'</option>').join('')+'</select></div>'+
    '<div class="bild-field"><div><div class="ttl">Dil ve saat bölgesi</div><div class="mut">Türkçe · tarih/saatler Europe/Istanbul; Binance verisi UTC</div></div><span class="pill ok">TR</span></div>'+
    '<div class="bild-field"><div><div class="ttl">Tercihleri sıfırla</div><div class="mut">Tema, vurgu rengi ve yenileme bu tarayıcıda varsayılana döner</div></div><button class="btn ghost" onclick="nmResetPrefs()">Sıfırla</button></div></div>'+
    '<div class="panel"><h3 style="margin-bottom:10px">Hızlı erişim</h3>'+
    [['risk','Risk'],['veri','Veri'],['kontrol','Kontrol'],['bildirimler','Bildirimler']].map(n=>'<div class="togglerow" style="cursor:pointer" onclick="goNav(\''+n[0]+'\')"><span>'+n[1]+'</span><span class="mut">›</span></div>').join('')+'</div>';
};
window.nmResetPrefs=function(){ if(!confirm('Görünüm ve yenileme tercihleri sıfırlansın mı?')) return;
  ['palette','accent','refresh_s'].forEach(k=>LS.set(k,null)); document.documentElement.setAttribute('data-palette','graphite');
  document.documentElement.setAttribute('data-theme','dark'); applyLook(); applyRefresh(); renderAyarlar(); };
window.ayarBackup=function(){
  setTimeout(nmBackupLoad,0);
  return '<div id="nmBackupBody"><p class="mut">Yükleniyor…</p></div>';
};
window.nmBackupLoad=async function(){
  const el=document.getElementById('nmBackupBody'); if(!el) return;
  const b=await fetchJSON('/api/backup/status');
  if(!b){ el.innerHTML='<div class="callout" style="color:var(--bad)">VERİ YOK — /api/backup/status ulaşılamadı</div>'; return; }
  el.innerHTML='<div class="panel" style="margin-bottom:14px"><h3 style="margin-bottom:10px">Backup · Yedekleme durumu <span class="livetag">CANLI</span></h3>'+
    '<div class="grid4" style="margin-bottom:0">'+
      '<div class="card"><div class="lbl">Son yedek (bekçi)</div><div class="val" style="font-size:16px">'+when(b.last_backup_ms)+'</div></div>'+
      '<div class="card"><div class="lbl">Yedekteki dosya</div><div class="val" style="font-size:16px">'+(b.files==null?'—':b.files)+'</div><div class="ctx">'+(b.size_mb==null?'—':b.size_mb+' MB')+'</div></div>'+
      '<div class="card"><div class="lbl">Yedek sürücüsünde boş alan</div><div class="val" style="font-size:16px">'+(b.free_gb==null?'—':b.free_gb+' GB')+'</div></div>'+
      '<div class="card"><div class="lbl">Son değişen yedek dosyası</div><div class="val" style="font-size:16px">'+when(b.last_file_ms)+'</div></div>'+
    '</div>'+
    '<div class="togglerow"><span>Hedef</span><span class="mut">'+esc(b.dest||'ayarlı değil (config.local.yaml paths.backup_dir)')+'</span></div>'+
    '<div class="togglerow"><span>Plan</span><span class="mut">'+esc(b.schedule)+'</span></div>'+
    '<div class="togglerow"><span>Kapsam</span><span class="mut">'+esc(b.scope)+'</span></div>'+
    (b.error?'<div class="callout" style="color:var(--bad)">'+esc(b.error)+'</div>':'')+
    '<button class="btn" style="margin-top:10px" onclick="nmBackupRun()"'+(b.configured?'':' disabled title="paths.backup_dir ayarlı değil"')+'>Şimdi yedekle (gerçek)</button><div id="nmBackupMsg" style="margin-top:8px"></div></div>';
};
window.nmBackupRun=async function(){
  if(!confirm('Günlük dosyaları şimdi yedek sürücüsüne kopyalansın mı? (yalnız kopyalar, silmez)')) return;
  const r=await postJSON('/api/backup/run',{});
  await nmBackupLoad();
  const m=document.getElementById('nmBackupMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">'+esc(r.data.status)+': '+r.data.copied+' kopyalandı, '+r.data.skipped+' aynıydı'+((r.data.failed||[]).length?', '+r.data.failed.length+' kopyalanamadı':'')+'</div>'
                        :'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>';
};

/* ---------------- UI-11 Veri ekranı ---------------- */
let VERI_Q='', VERI_F='ALL';
window.renderVeri=async function(){
  const el=document.getElementById('veriBody'); if(!el) return;
  if(!el.innerHTML) el.innerHTML='<p class="mut">Yükleniyor…</p>';
  const m=await fetchJSON('/api/data/market');
  window.NM_VERI=m; veriDraw();
};
window.veriSet=function(k,v){ if(k==='q') VERI_Q=v; else VERI_F=v; veriDraw(); };
function veriDraw(){
  const el=document.getElementById('veriBody'); if(!el) return; const m=window.NM_VERI;
  let h='<div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:8px;margin-bottom:12px"><div><p class="hello" style="font-size:20px">Veri <span class="livetag">'+(m&&m.available?'CANLI':'VERİ YOK')+'</span></p>'+
    '<p class="sub">Evren · abonelik · veri kalitesi · K1 (mainnet↔Demo) · defter ve likidasyon özellikleri (N1)</p></div><button class="chip2" onclick="renderVeri()">Yenile</button></div>';
  if(!m||!m.available){ el.innerHTML=h+'<div class="callout" style="color:var(--bad)">'+esc((m&&m.note)||'/api/data/market ulaşılamadı')+' — VERİ YOK</div>'; return; }
  const sc=m.scan||{}, pl=(m.pipeline||{}), sub=pl.subscriptions||{}, env=pl.environment||{}, k1=m.k1||{}, k1l=k1.last||{}, lq=m.liquidations||{};
  h+='<div class="grid4">'+
    '<div class="card"><div class="lbl">Evren</div><div class="val">'+(sc.count??'—')+'</div><div class="ctx">'+esc((sc.universe&&sc.universe.state)||'—')+' · güncelleme '+when(sc.last_apply_ms)+'</div></div>'+
    '<div class="card"><div class="lbl">Akış (abonelik)</div><div class="val">'+(sub.total_streams??'—')+'</div><div class="ctx">'+esc(sub.note||'')+'</div></div>'+
    '<div class="card"><div class="lbl">Veri kalitesi</div><div class="val">'+((sc.by_quality||{}).OK??0)+' OK</div><div class="ctx">bayat '+((sc.by_quality||{}).STALE??0)+' · ısınma '+((sc.by_quality||{}).WARMUP??0)+'</div></div>'+
    '<div class="card"><div class="lbl">K1 mark farkı P95</div><div class="val">'+(k1l.p95_bps==null?'—':k1l.p95_bps+' bps')+'</div><div class="ctx">'+(k1l.n==null?'ölçüm yok':k1l.n+'/'+k1l.of+' coin · '+esc(k1.status||''))+'</div></div></div>';
  h+='<div class="panel"><h3>ORTAM VE SÜREÇLER</h3><div class="togglerow"><span>Ortam</span><span class="mut">'+esc(env.label||'—')+'</span></div>'+
    '<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px;min-width:520px"><thead><tr><th>Parça</th><th>Coin</th><th>Saat farkı</th><th>Döngü</th><th>RAM</th><th>CPU</th><th>Mum mutabakatı</th><th>Yaş</th></tr></thead><tbody>'+
    (m.shards||[]).map(x=>'<tr><td>'+esc(x.file)+'</td><td>'+((x.universe||{}).subscribed??'—')+'</td><td>'+fmt(x.clock_offset_ms,0)+' ms</td><td>'+fmt(x.loop_lag_ms,1)+' ms</td><td>'+(((x.resources||{}).rss_mb)??'—')+' MB</td><td>%'+(((x.resources||{}).cpu_pct)??'—')+'</td><td>'+(x.recon_match_pct==null?'—':'%'+x.recon_match_pct)+'</td><td>'+fmt(x.age_s,0)+' sn</td></tr>').join('')+
    '</tbody></table></div>'+((sc.excluded||[]).length?'<p class="mut" style="font-size:11px;margin-top:6px">Evren dışı: '+sc.excluded.map(e=>esc(e.symbol)).join(', ')+'</p>':'')+'</div>';
  let rows=(m.symbols||[]).filter(r=>(!VERI_Q||r.symbol.includes(VERI_Q.toUpperCase()))&&(VERI_F==='ALL'||r.quality===VERI_F));
  const bk=m.book||{}, lb=lq.by_symbol||{};
  h+='<div class="panel"><h3>COİN BAŞI VERİ <span class="mut" style="font-size:10.5px;font-weight:400">'+rows.length+' / '+(m.symbols||[]).length+'</span></h3>'+
    '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px"><input id="veriQ" placeholder="Sembol ara" value="'+esc(VERI_Q)+'" oninput="veriSet(\'q\',this.value)" style="border:1px solid var(--line);border-radius:8px;padding:7px 10px;background:var(--panel2);color:var(--ink);font:inherit">'+
    ['ALL','OK','STALE','WARMUP'].map(q=>'<button class="chip2'+(VERI_F===q?' on':'')+'" onclick="veriSet(\'f\',\''+q+'\')">'+({ALL:'Tümü',OK:'OK',STALE:'Bayat',WARMUP:'Isınma'}[q])+'</button>').join('')+'</div>'+
    '<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px;min-width:760px"><thead><tr><th>Sembol</th><th>Kalite</th><th>Mark</th><th>Funding</th><th>Baz (bps)</th><th>Spread (bps)</th><th>Defter dengesizliği</th><th>Likidasyon (bugün)</th><th>Akış boşluğu</th></tr></thead><tbody>'+
    rows.map(r=>{ const b=bk[r.symbol]||{}; const band=Object.keys(b).find(k=>/^b\d+$/.test(k)); const l=lb[r.symbol];
      return '<tr><td><b>'+esc(r.symbol)+'</b></td><td><span class="pill '+({OK:'ok',STALE:'bad',WARMUP:'warn'}[r.quality])+'">'+r.quality+'</span>'+(r.stale?' <span class="mut">'+esc(r.stale.join(','))+'</span>':'')+'</td>'+
        '<td class="num">'+(r.mark??'—')+'</td><td class="num">'+(r.funding_rate==null?'—':(r.funding_rate*100).toFixed(4)+'%')+'</td><td class="num">'+fmt(r.basis_bps,2)+'</td>'+
        '<td class="num">'+fmt(b.spread_bps,3)+'</td><td class="num">'+(band&&b[band].imb!=null?band.slice(1)+' bps: '+b[band].imb:'—')+'</td>'+
        '<td class="num">'+(l?l.events+' · $'+Math.round(l.notional_usdt).toLocaleString('tr-TR'):'—')+'</td><td class="num">'+(r.agg_gaps??'—')+(r.missing_trades?' ('+r.missing_trades+' işlem)':'')+'</td></tr>'; }).join('')+
    '</tbody></table></div><p class="mut" style="font-size:11px;margin-top:6px">Defter: son kapanan mumdaki özellik (ham defter kaydedilmez). Likidasyon: '+esc(lq.note||'')+' · toplam '+((lq.total||{}).events??0)+' olay.</p></div>';
  h+='<div class="panel"><h3>K1 · MAİNNET ↔ DEMO</h3>'+
    (k1l.n!=null?'<div class="togglerow"><span>P50 / P95 / en büyük</span><span class="num">'+fmt(k1l.p50_bps)+' / '+fmt(k1l.p95_bps)+' / '+fmt(k1l.max_bps)+' bps</span></div>'+
      '<div class="togglerow"><span>En farklı coinler</span><span class="mut">'+Object.entries(k1l.worst||{}).map(([s,v])=>esc(s)+' '+v).join(', ')+'</span></div>':'<p class="mut">Ölçüm yok.</p>')+
    (k1.filters?'<div class="togglerow"><span>exchangeInfo filtreleri</span><span class="mut">'+(k1.filters.checked??'—')+' kontrol · fark '+((k1.filters.mismatches||[]).length)+' · Demo\'da yok '+((k1.filters.missing_on_demo||[]).length)+'</span></div>':'')+'</div>';
  el.innerHTML=h;
  const q=document.getElementById('veriQ'); if(q&&VERI_Q){ q.focus(); q.setSelectionRange(VERI_Q.length,VERI_Q.length); }
}

/* Connections: bekleyen fazlar + Demo anahtar girişi (yalnız bu bilgisayar) */
window.ayarConnectionsReal=async function(){
  await O.ayarConnectionsReal();
  const body=document.getElementById('ayarConnBody'); if(!body) return;
  body.querySelectorAll('.panel').forEach(p=>{
    const h=p.querySelector('h3'); if(!h) return; const t=h.textContent;
    if(t.indexOf('Haber Kaynakları')===0) p.outerHTML='<div class="panel" id="nmNewsSrc" style="margin-bottom:12px"><h3>Haber Kaynakları</h3><p class="mut">Yükleniyor…</p></div>';
  });
  nmNewsSrcRender();
  const form=document.createElement('div');
  form.innerHTML='<div class="panel" style="margin-bottom:12px"><h3>Binance Demo anahtarı gir / değiştir</h3>'+
    '<p class="mut" style="font-size:11.5px">Yalnız bu bilgisayardan (127.0.0.1) kaydedilir; Windows DPAPI ile şifrelenir, hiçbir ekranda geri gösterilmez. Bot yeniden başlatılınca kullanılır.</p>'+
    '<input id="nmKey" type="password" autocomplete="off" placeholder="API Key" style="width:100%;margin:6px 0;border:1px solid var(--line);border-radius:8px;padding:8px;background:var(--panel2);color:var(--ink)">'+
    '<input id="nmSec" type="password" autocomplete="off" placeholder="Secret Key" style="width:100%;margin:6px 0;border:1px solid var(--line);border-radius:8px;padding:8px;background:var(--panel2);color:var(--ink)">'+
    '<button class="btn" onclick="nmSaveKey()">Anahtarı kaydet (gerçek)</button><div id="nmKeyMsg" style="margin-top:8px"></div></div>';
  body.appendChild(form.firstChild);
  const c=await fetchJSON('/api/cloud/status'), cfg=await fetchJSON('/api/backtest/config');
  if(c){
    const sids=((cfg&&cfg.strategies)||[]).filter(x=>x.available).map(x=>x.strategy_id);
    const pl=c.plan||{};
    const cf=document.createElement('div');
    cf.innerHTML='<div class="panel" style="margin-bottom:12px"><h3>Bulut backtest (GitHub Actions) <span class="livetag">CANLI</span></h3>'+
      '<p class="mut" style="font-size:11.5px">Optimizasyon GitHub sunucularında koşar (ev bilgisayarına yük yok); sonuç şifreli gelir, kapıdan geçen aday Otomatik Backtest\'te ONAY BEKLER. Token ve anahtar yalnız bu bilgisayardan girilir/gösterilir; DPAPI ile şifreli saklanır. '+esc(c.schedule||'')+'</p>'+
      '<div class="togglerow"><span>Repo</span><span><input id="nmClRepo" value="'+esc(c.repo||'')+'" style="width:200px"> <select id="nmClOn"><option value="true"'+(c.enabled?' selected':'')+'>senkron açık</option><option value="false"'+(c.enabled?'':' selected')+'>kapalı</option></select> <button class="btn ghost" onclick="nmClSet()">Kaydet</button></span></div>'+
      '<div class="togglerow"><span>GitHub token (Actions read + Variables read/write)</span><span>'+(c.token_stored?'<span class="pill ok">KAYITLI · '+esc(c.token_masked)+'</span>':'<span class="pill off">YOK</span>')+' <input id="nmClTok" type="password" autocomplete="off" placeholder="github_pat_…" style="width:180px"> <button class="btn ghost" onclick="nmClTok()">Kaydet</button></span></div>'+
      '<div class="togglerow"><span>Sonuç anahtarı (GitHub Secret NMEMOBOT_RESULT_KEY)</span><span>'+(c.key_stored?'<span class="pill ok">VAR</span> <button class="btn ghost" onclick="nmClKey(\'reveal\')">Göster (bu bilgisayar)</button>':'<button class="btn ghost" onclick="nmClKey(\'generate\')">Anahtar üret</button>')+'</span></div>'+
      '<div id="nmClKeyOut"></div>'+
      '<h4 style="margin:10px 0 4px">Günlük plan</h4><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">'+
      '<select id="nmClS" multiple size="4" style="min-width:230px">'+sids.map(x=>'<option'+((pl.strategies||[]).includes(x)?' selected':'')+'>'+esc(x)+'</option>').join('')+'</select>'+
      '<label class="mut">Pencere (gün) <input id="nmClW" type="number" value="'+(pl.window_days||365)+'" style="width:70px"></label>'+
      '<label class="mut">OOS (gün) <input id="nmClO" type="number" value="'+(pl.oos_days||90)+'" style="width:60px"></label>'+
      '<label class="mut">Deneme <input id="nmClN" type="number" value="'+(pl.n_trials||50)+'" style="width:70px"></label>'+
      '<button class="btn" onclick="nmClPlan()">Planı ve girdileri GitHub\'a gönder</button> <button class="btn ghost" onclick="nmClSync()">Şimdi senkronla</button></div>'+
      '<div class="mut" style="font-size:11px;margin-top:6px">Son kontrol: '+when(c.last_check_ms)+(c.last_error?' · Son hata: '+esc(c.last_error):'')+' · içe aktarılan koşu: '+esc(c.imported_count)+
      (c.plan_pushed?' · plan: '+esc(c.plan_pushed.message):'')+(c.persistent_available?'':' · güvenli saklama yok: '+esc(c.persistent_reason))+'</div><div id="nmClMsg"></div></div>';
    body.appendChild(cf.firstChild);
  }
};
async function nmNewsSrcRender(){
  const box=document.getElementById('nmNewsSrc'); if(!box) return;
  const n=await fetchJSON('/api/news/sources');
  if(!n){ box.innerHTML='<h3>Haber Kaynakları</h3><p class="mut">VERİ YOK — /api/news/sources ulaşılamadı</p>'; return; }
  const st=n.settings||{}, off=st.disabled_sources||[];
  const hp=h=>'<span class="pill '+({HEALTHY:'ok',CHECK_FAILED:'bad',PARSE_FAILED:'bad',STALE:'warn',DISABLED:'off'}[h]||'off')+'">'+esc(h||'—')+'</span>';
  box.innerHTML='<h3>Haber Kaynakları · Haber Actor <span class="livetag">CANLI</span></h3>'+
    '<p class="mut" style="font-size:11.5px">'+esc(n.note)+' Süreç: '+(n.process_alive?'çalışıyor':'görünmüyor (bekçi başlatır: python -m nmemobot haber)')+' · '+esc(n.news_source_live)+'</p>'+
    '<div class="togglerow"><span>Kaynak yoklama</span><span><select id="nmNsOn"><option value="true"'+(st.enabled?' selected':'')+'>açık</option><option value="false"'+(st.enabled?'':' selected')+'>kapalı</option></select></span></div>'+
    '<div class="togglerow"><span>İletişim adresi (User-Agent)</span><span>'+
      '<input id="nmNsContact" value="'+esc(st.contact||'')+'" placeholder="memo@ornek.com" style="width:230px">'+
      '</span></div>'+
    '<p class="mut" style="font-size:11.5px;margin:2px 0 8px">Fed, BLS, SEC gibi resmi kaynaklar isteğin User-Agent başlığında iletişim bilgisi bekler; boş bırakılırsa yoklama yine yapılır ama bu kaynaklar engelleyebilir. Yalnız giden isteğe eklenir; denetim kaydına ve rapora yazılmaz.</p>'+
    '<div class="togglerow"><span>Aralık (sn): RSS / sayfa / takvim</span><span><input id="nmNsR" type="number" value="'+esc(st.rss_interval_s)+'" style="width:64px"> <input id="nmNsP" type="number" value="'+esc(st.page_interval_s)+'" style="width:64px"> <input id="nmNsC" type="number" value="'+esc(st.calendar_interval_s)+'" style="width:76px"></span></div>'+
    '<div style="overflow-x:auto"><table class="newstable" style="font-size:11.5px"><thead><tr><th>Kullan</th><th>Kaynak</th><th>Tür</th><th>Sağlık</th><th>Son başarılı</th><th>Hata</th></tr></thead><tbody>'+
    (n.sources||[]).map(s=>'<tr><td>'+(s.kind==='binance_ws'?'<span class="mut">anahtarlı · yok</span>':(s.key&&s.key.gerekli&&!s.key.girilmis)?'<span class="mut" title="Ayarlar › Bağlantılar › Haber Kaynakları">anahtar yok</span>':'<input type="checkbox" class="nmNsSrc" data-id="'+esc(s.source_id)+'"'+(off.includes(s.source_id)?'':' checked')+'>')+'</td><td>'+esc(s.name)+' <span class="mut">'+esc(s.tier)+(s.required?' · zorunlu':'')+'</span></td><td>'+esc(s.kind)+'</td><td>'+hp(s.health)+'</td><td>'+when(s.last_success_ms)+'</td><td class="mut">'+esc(s.last_error?(s.last_error.status+' '+(s.last_error.detail||'')).slice(0,80):'—')+'</td></tr>').join('')+'</tbody></table></div>'+
    '<div style="margin-top:8px"><button class="btn" onclick="nmNsSave()">Kaydet</button> <span class="mut" style="font-size:11px">Son başarılı kontrol: '+when(n.last_successful_check_ms)+' · bugünkü olay: '+esc(n.events_day==null?'—':n.events_day)+'</span></div><div id="nmNsMsg"></div>';
}
window.nmNsSave=async()=>{ const off=[...document.querySelectorAll('.nmNsSrc')].filter(c=>!c.checked).map(c=>c.dataset.id);
  const b={enabled:document.getElementById('nmNsOn').value==='true',disabled_sources:off,rss_interval_s:Number(document.getElementById('nmNsR').value),
    page_interval_s:Number(document.getElementById('nmNsP').value),calendar_interval_s:Number(document.getElementById('nmNsC').value),
    contact:document.getElementById('nmNsContact').value.trim()};
  if(!confirm('Haber kaynağı ayarı kaydedilsin mi?'+(b.enabled?' (yoklama AÇIK — kapı yine SHADOW ise karara etkisi yok)':''))) return;
  const r=await postJSON('/api/news/sources',b); const m=document.getElementById('nmNsMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">Kaydedildi — '+esc(r.data.note)+'</div>':'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>';
  if(r.ok) setTimeout(nmNewsSrcRender,400); };
async function clPost(url,body,what,ask){
  if(ask&&!confirm(what+' GERÇEKTEN yapılsın mı?')) return null;
  const r=await postJSON(url,body); const m=document.getElementById('nmClMsg');
  if(m) m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">'+what+': tamam'+(r.data&&r.data.note?' — '+esc(r.data.note):'')+'</div>':'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+(r.data&&r.data.errors?' · '+esc(r.data.errors.join('; ')):'')+'</div>';
  return r;
}
window.nmClSet=()=>clPost('/api/cloud/settings',{repo:document.getElementById('nmClRepo').value.trim(),enabled:document.getElementById('nmClOn').value==='true'},'Bulut ayarı',true);
window.nmClTok=async()=>{ const t=document.getElementById('nmClTok'); const v=t.value; t.value=''; await clPost('/api/cloud/token',{token:v},'Token kaydı',true); };
window.nmClKey=async(a)=>{ const r=await clPost('/api/cloud/key',{action:a},a==='generate'?'Anahtar üretimi':'Anahtarı göster',a==='generate');
  if(r&&r.ok){ const o=document.getElementById('nmClKeyOut'); if(o) o.innerHTML='<div class="callout">GitHub → Settings → Secrets and variables → Actions → New repository secret · Ad: <b>'+esc(r.data.secret_name)+'</b> · Değer: <code style="user-select:all">'+esc(r.data.key)+'</code> (sayfadan çıkınca kaybolur)</div>'; } };
window.nmClPlan=()=>{ const sel=[...document.getElementById('nmClS').selectedOptions].map(o=>o.value);
  clPost('/api/cloud/plan',{strategies:sel,window_days:Number(document.getElementById('nmClW').value),oos_days:Number(document.getElementById('nmClO').value),n_trials:Number(document.getElementById('nmClN').value),confirm:true},'Bulut planı gönderimi',true); };
window.nmClSync=()=>clPost('/api/cloud/sync',{},'Senkron',false);
window.nmSaveKey=async function(){
  const k=document.getElementById('nmKey'), s=document.getElementById('nmSec'), m=document.getElementById('nmKeyMsg');
  if(!k.value||!s.value){ m.innerHTML='<div class="callout" style="color:var(--bad)">İki alan da gerekli.</div>'; return; }
  if(!confirm('Demo API anahtarı bu bilgisayara şifreli kaydedilsin mi?')) return;
  const r=await postJSON('/api/binance/save',{api_key:k.value,api_secret:s.value});
  k.value=''; s.value='';
  m.innerHTML=r.ok?'<div class="callout" style="color:var(--good)">Kaydedildi: '+esc(r.data.masked)+' — botu yeniden başlatın.</div>'
                  :'<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>';
};

/* ---------------- Stratejiler: gerçek kimlikler S20_SUPERTREND biçiminde ---------------- */
window.stratRealGroupItems=function(roster,group){
  if(!roster||!roster.items) return [];
  return roster.items.filter(it=>STRAT_TEMEL_IDS.includes(String(it.strategy_id).slice(0,3))===(group==='temel'));
};

/* ---------------- Backtest › Manuel: desteklenmeyen girdiler BEKLİYOR ---------------- */
window.renderBtManuelReal=async function(){
  await O.renderBtManuelReal();
  const el=document.getElementById('btManuelBody'); if(!el) return;
  const lock=(sel,ph)=>el.querySelectorAll(sel).forEach(i=>{ i.disabled=true; i.checked=false;
    const lab=i.closest('label'); if(lab&&!lab.querySelector('.nm-bekliyor')) lab.insertAdjacentHTML('beforeend',' '+pendTag(ph)); });
  lock('input[onchange*="slippage_bps"]','N5 kalan (kayma 1 tick sabit)');
  lock('input[onchange*="include_slippage"]','N5 kalan');
  lock('input[onchange*="trailing_compare"]','N5-03');
  lock('input[onchange*="proof_desk"]','varyant koşuları (karne: sonuç ekranında Kanıt Masası)');
  if(window.BT_REAL_DRAFT){ Object.assign(BT_REAL_DRAFT,{slippage_bps:0,include_slippage:false,trailing_compare:false,proof_desk:false}); }
};

/* Kaynaklar arası haber tekrarı (GÖLGE): aynı olay kaç beslemede çıkıyor. Kapı bu sayımı kullanmaz. */
window.nmNewsDedupRender=async function(){
  const el=document.getElementById('nmNewsDedup'); if(!el) return;
  const d=await fetchJSON('/api/news/dedup');
  if(!d||d.durum==='UNRATED'){ el.innerHTML='Haber tekrarı: <span class="pill off">ÖLÇÜLMEDİ</span> '+esc((d&&d.neden)||'veri yok'); return; }
  const ck=Object.keys(d.en_cok_ortak_kaynak||{});
  el.innerHTML='Haber tekrarı (gölge): <b>'+d.toplam+'</b> kayıt → <b>'+d.benzersiz_olay+'</b> benzersiz olay'+
    (d.fazladan_kayit?' · <b>'+d.fazladan_kayit+'</b> fazladan kayıt ('+d.tekrar_eden_grup+' grup)':' · tekrar yok')+
    (ck.length?'<br>En çok birlikte çıkan beslemeler: '+esc(ck.map(k=>k+' ×'+d.en_cok_ortak_kaynak[k]).join(' · ')):'')+
    '<br><span style="font-size:10.5px">'+esc(d.not||'')+'</span>';
};

/* ---------------- Kontrol: faz bekleyen düğümler ---------------- */
const NODE_PH={};
window.kontrolRealEval=function(id,d){
  const ph=NODE_PH[id];
  if(ph && (ph[0]===null ? (id==='piyasa-rejimi') : NM_PENDING[ph[0]]))
    return {state:'PENDING',rows:[['Durum','BEKLİYOR · '+ph[1]],['Not','Bu bileşen N-Memobot\'ta henüz yok; sahte durum gösterilmez.']]};
  if(id==='piyasa-rejimi'){ const om=((d.stats||{}).observe||{}).models||{}, a=om.SM18, b=om.SM28;
    if(!a&&!b) return {state:'UNKNOWN',rows:[['Durum','SM18 (rejim) / SM28 (HMM) gözlemde değil'],['Açmak','İstatistik Kütüphanesi › global + SM18 OBSERVE']]};
    const r=(a&&a.result)||{};
    return {state:'OK',rows:[['Piyasa rejimi (SM18, BTC 15m)',r.market_regime||'—'],['Volatilite rejimi',r.volatility_regime||'—'],
      ['HMM (SM28)',b&&b.result?('durum '+(b.result.state_now!=null?b.result.state_now:'—')+' (0 = en sakin)'):'kapalı'],
      ['Son gözlem',when(((d.stats||{}).observe||{}).at_ms)],['Not','gözlem: karar yolu okumaz']]}; }
  if(id==='haber-ajan'){ const n=d.news; if(!n) return {state:'UNKNOWN',rows:[['Durum','/api/news/summary ulaşılamadı']]};
    const act=(n.windows||[]).filter(w=>w.active);
    return {state:(/^(YOK|KAPALI)/.test(n.news_source||'')||(n.sources_failing||[]).length)?'WARN':'OK',rows:[['Kapı modu',n.mode+' · '+n.scenario],['Haber kaynağı',n.news_source],
      ['Aktif bekleme penceresi',act.length?act.map(w=>w.topic).join(', '):'yok'],['Son denetimler',n.checks+' (engel olacak: '+n.would_block+')'],
      ['Kaynak sağlığı',n.sources_enabled?(n.sources_healthy+'/'+n.sources_enabled+' sağlıklı'+((n.sources_failing||[]).length?' · başarısız '+n.sources_failing.join(', '):'')):'Haber Actor kapalı'],
      ['Son başarılı kontrol',when(n.last_successful_check_ms)]]}; }
  const ev=O.kontrolRealEval(id,d);
  return ev;
};
window.hcCls=s=>s==='PENDING'?'off':O.hcCls(s);
window.hcLbl=s=>s==='PENDING'?'BEKLİYOR':O.hcLbl(s);
window.kontrolRealNodeCard=function(n,d){ const h=O.kontrolRealNodeCard(n,d); const ph=NODE_PH[n.id];
  return (ph&&h.indexOf('BEKLİYOR')>=0)?h.replace('BEKLİYOR','BEKLİYOR · '+esc(ph[1])):h; };

/* ---------------- Takvim: yıl görünümü (UI-03 kalan) — gerçek kapanmış işlemler (CAL_REAL_LIST) ---------------- */
window.NM_CAL_MODE='month';
const MONTHS_TR=['Ocak','Şubat','Mart','Nisan','Mayıs','Haziran','Temmuz','Ağustos','Eylül','Ekim','Kasım','Aralık'];
window.nmCalMode=function(m){ window.NM_CAL_MODE=m; document.querySelectorAll('#scr-takvim .seg button').forEach(b=>b.classList.toggle('on',(m==='year')===(b.textContent.trim()==='Yıl'))); renderCalendarReal(); };
const _calMonth=window.renderCalendarReal, _calShift=window.shiftMonthReal;
window.shiftMonthReal=function(d){ if(window.NM_CAL_MODE==='year'){ CUR_MONTH.y+=d; renderCalendarReal(); } else _calShift(d); };
window.nmCalOpenMonth=function(y,m){ CUR_MONTH={y:y,m:m}; nmCalMode('month'); };
window.renderCalendarReal=function(){
  const g=document.getElementById('calGrid'); if(!g) return;
  const sh=document.querySelectorAll('#scr-takvim .sechead')[1];
  if(window.NM_CAL_MODE!=='year'){ g.style.cssText=''; if(sh) sh.textContent='Bu Ay'; return _calMonth(); }
  if(!CAL_REAL_LIST){ loadCalendarReal(); return; }
  const y=CUR_MONTH.y, list=CAL_REAL_LIST.filter(t=>t.date.slice(0,4)===String(y));
  const byM=Array.from({length:12},()=>[]), byD={};
  list.forEach(t=>{ byM[Number(t.date.slice(5,7))-1].push(t); (byD[t.date]=byD[t.date]||[]).push(t); });
  const sum=a=>a.reduce((s,t)=>s+t.usd,0);
  const net=sum(list), wins=list.filter(t=>t.usd>0).length, days=Object.keys(byD);
  const mNet=byM.map(sum), act=mNet.map((v,i)=>[v,i]).filter(x=>byM[x[1]].length);
  const best=act.length?act.reduce((a,b)=>b[0]>a[0]?b:a):null, worst=act.length?act.reduce((a,b)=>b[0]<a[0]?b:a):null;
  const maxDay=Math.max(1,...days.map(d=>Math.abs(sum(byD[d]))));
  document.getElementById('calStats').innerHTML=
    '<div><div class="l">Yıl Net</div><div class="v num '+(list.length?(net>=0?'good':'bad'):'')+'">'+(list.length?fmtUsd(net):'—')+'</div></div>'+
    '<div><div class="l">İşlem</div><div class="v">'+list.length+'</div><div class="x">'+days.length+' işlem günü</div></div>'+
    '<div><div class="l">Kazanma Oranı</div><div class="v">'+(list.length?'%'+(100*wins/list.length).toFixed(1):'—')+'</div></div>'+
    '<div><div class="l">Pozitif Ay</div><div class="v">'+(act.length?act.filter(x=>x[0]>0).length+'/'+act.length:'—')+'</div></div>'+
    '<div><div class="l">En İyi &amp; En Kötü Ay</div><div class="v" style="font-size:12.5px;line-height:1.5"><span class="good num">'+(best?fmtUsd(best[0])+' '+MONTHS_TR[best[1]]:'—')+'</span><br><span class="bad num">'+(worst?fmtUsd(worst[0])+' '+MONTHS_TR[worst[1]]:'—')+'</span></div></div>'+
    '<div><div class="l">Kaynak</div><div class="v" style="font-size:12px">BINANCE DEMO</div><div class="x">kapanmış işlemler</div></div>';
  g.style.cssText='display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px';
  g.innerHTML=MONTHS_TR.map((mn,mi)=>{ const first=new Date(y,mi,1), off=(first.getDay()+6)%7, nd=new Date(y,mi+1,0).getDate();
    let cells=''; for(let i=0;i<off;i++) cells+='<i></i>';
    for(let d=1;d<=nd;d++){ const ds=y+'-'+String(mi+1).padStart(2,'0')+'-'+String(d).padStart(2,'0'), a=byD[ds];
      const u=a?sum(a):null, inten=a?Math.min(1,Math.abs(u)/maxDay):0;
      cells+='<i title="'+ds+(a?' · '+a.length+' işlem · '+fmtUsd(u):'')+'" onclick="event.stopPropagation();openDayReal(\''+ds+'\')" style="cursor:pointer;aspect-ratio:1;border-radius:3px;background:'+(a?'color-mix(in srgb, '+(u>=0?'var(--good)':'var(--bad)')+' '+Math.round(20+inten*60)+'%, var(--panel2))':'var(--panel2)')+(ds===todayStr()?';outline:1px solid var(--acc)':'')+'"></i>'; }
    return '<div class="panel" style="margin:0;padding:10px;cursor:pointer" onclick="nmCalOpenMonth('+y+','+(mi+1)+')" title="Ay görünümüne geç">'+
      '<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px"><b style="font-size:12.5px">'+mn+'</b><span class="num '+(byM[mi].length?(mNet[mi]>=0?'good':'bad'):'mut')+'" style="font-size:11.5px">'+(byM[mi].length?fmtUsd(mNet[mi]):'—')+'</span></div>'+
      '<div style="display:grid;grid-template-columns:repeat(7,1fr);gap:2px">'+cells+'</div>'+
      '<div class="mut" style="font-size:10.5px;margin-top:5px">'+byM[mi].length+' işlem</div></div>'; }).join('');
  document.getElementById('calMonthLbl').textContent=String(y);
  if(sh) sh.textContent='Bu Yıl';
  const msg=document.getElementById('monthStatGrid');
  if(msg) msg.innerHTML=MONTHS_TR.map((mn,i)=>byM[i].length?'<div class="card"><div class="lbl">'+mn+'</div><div class="val '+(mNet[i]>=0?'good':'bad')+'">'+fmtUsd(mNet[i])+'</div><div class="ctx">'+byM[i].length+' işlem</div></div>':'').join('')||'<div class="card"><div class="lbl">'+y+'</div><div class="val">—</div><div class="ctx">kapanmış işlem yok</div></div>';
  const wd=[0,0,0,0,0,0,0]; list.forEach(t=>{ wd[(new Date(t.date+'T00:00:00').getDay()+6)%7]+=t.usd; });
  const wb=document.getElementById('weekdayBars'), mx=Math.max(1,...wd.map(Math.abs)), wn=['Pzt','Sal','Çar','Per','Cum','Cmt','Paz'];
  if(wb) wb.innerHTML=wd.map((v,i)=>'<div class="togglerow"><span>'+wn[i]+'</span><span style="display:flex;align-items:center;gap:8px"><span style="display:inline-block;height:8px;width:'+Math.round(120*Math.abs(v)/mx)+'px;background:'+(v>=0?'var(--good)':'var(--bad)')+';border-radius:4px"></span><span class="num">'+(v?fmtUsd(v):'—')+'</span></span></div>').join('');
  const bw=document.getElementById('bestWd'); if(bw) bw.textContent='· '+y+' yılı';
};

/* ---------------- Risk ekranı: gerçek ayarlar ---------------- */
window.NM_RISK=null;
async function loadRiskReal(){
  const [panel,lim,g,tr,md,h,pol,sh]=await Promise.all([getRiskPanelReal(),fetchJSON('/api/risk/limits'),fetchJSON('/api/risk/entry-guards'),
    fetchJSON('/api/trailing'),fetchJSON('/api/modes'),fetchJSON('/api/health'),fetchJSON('/api/risk/policy'),fetchJSON('/api/risk/shadow')]);
  NM_RISK={panel,lim,g,tr,md,h,pol,sh};
}
function inRow(lbl,sub,inner){ return '<div class="bild-field"><div><div class="ttl">'+lbl+'</div>'+(sub?'<div class="mut">'+sub+'</div>':'')+'</div>'+inner+'</div>'; }
const inSt='width:120px;border:1px solid var(--line);border-radius:8px;padding:7px 10px;background:var(--panel2);color:var(--ink);font:inherit;text-align:right';
function numIn(id,v,step){ return '<input type="number" id="'+id+'" value="'+(v??'')+'" step="'+(step||'any')+'" style="'+inSt+'">'; }
function boolIn(id,v){ return '<select id="'+id+'" style="'+inSt+'"><option value="true"'+(v?' selected':'')+'>açık</option><option value="false"'+(!v?' selected':'')+'>kapalı</option></select>'; }
function selIn(id,v,opts){ return '<select id="'+id+'" style="'+inSt+'">'+opts.map(o=>'<option'+(o===v?' selected':'')+'>'+o+'</option>').join('')+'</select>'; }
const GUARD_FIELDS=[['enabled','Giriş korumaları','bool','Kapalıyken aşağıdaki sınırlar uygulanmaz'],['stops_in_row','Art arda stop sınırı','int','bu kadar stop sonrası bekleme'],
  ['stops_in_row_cooldown_min','Art arda stop sonrası bekleme (dk)','int'],['daily_stop_limit','Günlük stop sınırı','int'],
  ['scope','Günlük sayaç kapsamı','sel:GLOBAL,SYMBOL,STRATEGY,STRATEGY_SYMBOL'],['low_profit_lookback','Kârsız coin: geriye bakış (işlem)','int'],
  ['low_profit_block_h','Kârsız coin dışlama süresi (sa)','int'],['symbol_daily_loss_enabled','Coin günlük zarar sınırı','bool'],
  ['max_daily_symbol_loss_usdt','Coin günlük zarar sınırı (USDT)','num']];
function riskRealHtml(){
  const R=NM_RISK||{}, P=R.panel, L=R.lim, G=R.g, T=R.tr, M=R.md;
  const eff=(L&&L.effective)||{}, fl=(L&&L.fields)||{};
  let h='<div style="margin-bottom:14px"><p class="hello" style="font-size:20px">Risk &amp; Giriş Kısıtlamaları <span class="livetag">CANLI</span></p><p class="sub">BINANCE DEMO · gerçek risk motoru (N3) ayarları · değişikliği yalnız kullanıcı yapar, yukarı ya da aşağı</p></div>';
  h+='<div class="grid4">'+riskTopCards()+'</div>';
  h+='<div class="panel"><h3>RİSK LİMİTLERİ <span class="livetag">CANLI</span></h3>'+
    (L?Object.keys(fl).map(k=>'<div class="togglerow"><span>'+esc(fl[k].label)+'</span><span class="num">'+fmt(eff[k],k==='leverage'||k==='max_positions'?0:2)+' '+esc(fl[k].unit||'')+'</span></div>').join(''):'<p class="mut">VERİ YOK</p>')+
    (L&&L.info?'<p class="mut" style="font-size:11px">v'+esc(L.info.version)+' · '+esc(L.info.by||L.info.source||'—')+' · '+when(L.info.updated_at_ms)+'</p>':'')+
    '<button class="btn ghost" onclick="goNav(\'ayarlar\');ayarSection(\'protection\')">Limitleri düzenle → Ayarlar › Protection</button></div>';
  const gs=(G&&G.settings)||{};
  h+='<div class="panel"><h3>GİRİŞ KORUMALARI <span class="livetag">CANLI</span>'+(G&&G.error?' <span class="pill bad">dosya hatalı: '+esc(G.error)+'</span>':'')+'</h3>'+
    (G?GUARD_FIELDS.map(([k,l,t,sub])=>inRow(l,sub,t==='bool'?boolIn('nmG_'+k,gs[k]):t.startsWith('sel:')?selIn('nmG_'+k,gs[k],t.slice(4).split(',')):numIn('nmG_'+k,gs[k],t==='int'?1:'any'))).join('')+
      '<button class="btn" onclick="nmSaveGuards()">Giriş korumalarını kaydet (gerçek)</button><div id="nmGMsg" style="margin-top:8px"></div>':'<p class="mut">VERİ YOK</p>')+'</div>';
  const tg=(T&&T.general)||{};
  h+='<div class="panel"><h3>ORTAK TAKİP EDEN STOP (genel) <span class="livetag">CANLI</span></h3>'+
    (T?inRow('Takip eden stop','tüm stratejiler (strateji bazında DEFAULT/OFF/CUSTOM komutla)',boolIn('nmT_enabled',tg.enabled))+
      inRow('Etkinleşme (R)','',numIn('nmT_activation_r',tg.activation_r))+inRow('Takip mesafesi (ATR ×)','',numIn('nmT_atr_mult',tg.atr_mult))+
      inRow('ATR periyodu','',numIn('nmT_atr_period',tg.atr_period,1))+
      '<p class="mut" style="font-size:11px">Sürüm '+esc(T.version)+' · değişiklik yeni açılan pozisyonlara uygulanır.</p>'+
      '<button class="btn" onclick="nmSaveTrail()">Takip stopunu kaydet (gerçek)</button><div id="nmTMsg" style="margin-top:8px"></div>':'<p class="mut">VERİ YOK</p>')+'</div>';
  const mm=(M&&M.modes)||{};
  h+='<div class="panel"><h3>ÇALIŞMA MODLARI <span class="livetag">CANLI</span></h3>'+
    (M?inRow('Manuel teyit','açıkken strateji niyetleri onay bekler (varsayılan kapalı)',boolIn('nmM_operator_confirm',mm.operator_confirm))+
      inRow('Bot dışı pozisyon politikası','REPORT: yalnız raporla · CLOSE: kapat',selIn('nmM_external_policy',mm.external_policy,(M.choices&&M.choices.external_policy)||['REPORT','CLOSE']))+
      inRow('Çok bacaklı yürütme (S17/S19)','kapalı (varsayılan) = GÖLGE: kararlar kaydedilir, emir gitmez · açık = grup emri Risk\'ten geçer',boolIn('nmM_multileg_enabled',mm.multileg_enabled))+
      '<button class="btn" onclick="nmSaveModes()">Modları kaydet (gerçek)</button><div id="nmMMsg" style="margin-top:8px"></div>':'<p class="mut">VERİ YOK</p>')+'</div>';
  const hc=n=>R.h&&R.h.checks?R.h.checks.find(c=>c.name===n):null;
  const st=c=>c?'<span class="pill '+({OK:'ok',WARN:'warn',FAIL:'bad'}[c.state]||'off')+'">'+esc(c.state)+'</span> <span class="mut" style="font-size:11px">'+esc(c.detail)+'</span>':'<span class="pill off">UNKNOWN</span>';
  const ts=P&&P.trading_state, ks=P&&P.kill_switch;
  const gates=[['Veri bütünlüğü / güncellik',st(hc('sembol verisi'))],['Borsa hesap ve pozisyon mutabakatı',st(hc('işlem mutabakatı'))],
    ['Sembol / kontrat doğrulaması','<span class="pill ok">KURAL</span> <span class="mut" style="font-size:11px">instrument yoksa niyet reddi (UNRATED)</span>'],
    ['Risk limiti ve teminat',st(hc('risk ayarları'))],['Tekrarlanan emir / idempotency','<span class="pill ok">KURAL</span> <span class="mut" style="font-size:11px">bekleyen emir varken ikinci giriş yok</span>'],
    ['Quant VAL / locked OOS / model kanıtı',pendTag('VAL')],
    ['İşlem yetkisi ve güvenli hata durumu',P?('<span class="pill '+(ts==='ACTIVE'&&!ks?'ok':'warn')+'">'+esc(ts||'—')+'</span> <span class="mut" style="font-size:11px">kill switch '+(ks?'AÇIK':'kapalı')+'</span>'):'<span class="pill off">UNKNOWN</span>'],
    ['Kaldıraç / margin modu','<span class="pill ok">İZOLE</span> <span class="mut" style="font-size:11px">kaldıraç '+fmt(eff.leverage,0)+'x</span>']];
  h+='<div class="panel"><h3>ZORUNLU RİSK KAPILARI · KAPATILAMAZ</h3>'+gates.map(g=>'<div class="togglerow"><span>'+g[0]+'</span><span>'+g[1]+'</span></div>').join('')+'</div>';
  const hist=(L&&L.history)||[];
  h+='<div class="panel"><h3>POLİTİKA KAYIT GEÇMİŞİ <span class="livetag">CANLI</span></h3>'+(hist.length?hist.slice().reverse().slice(0,15).map(x=>
    '<div class="togglerow"><span>'+when(x.at_ms)+' · '+esc(x.by)+'</span><span class="mut" style="font-size:11.5px">'+((x.changes||[]).map(c=>esc(c.label||c.field)+' '+c.old+'→'+c.new).join(', ')||esc(x.note||''))+'</span></div>').join(''):'<p class="mut" style="font-size:12.5px">Henüz değişiklik yok.</p>')+'</div>';
  h+=riskPolicyHtml(R.pol);
  h+=riskShadowHtml(R.sh);
  return h;
}
/* RISK genişletilmiş politika (risk/policy_ext.py): haftalık/aylık kayıp, VaR/ES, korelasyon — gerçek ayar + canlı ölçüm */
const POL_ORDER=['weekly_loss_limit_pct','monthly_loss_limit_pct','var_limit_pct','es_limit_pct','var_confidence','var_window_days','corr_threshold','max_correlated_positions','corr_window_days'];
const PROTO_MAP={'Günlük net kayıp limiti':'Risk limitleri › Günlük zarar limiti','Haftalık net kayıp limiti':'bu panel','Aylık net kayıp limiti':'bu panel',
  'Azami portföy drawdown':'Risk limitleri › Düşüş kilidi eşiği','Ardışık kayıp limiti':'Giriş korumaları › Art arda stop sınırı','Kayıp sonrası bekleme':'Giriş korumaları › bekleme (dk)',
  'İşlem başına risk':'Risk limitleri › İşlem başı risk','Toplam açık stop riski':'Risk limitleri › Toplam ayrılmış risk','Toplam brüt maruziyet':'Risk limitleri › Brüt nominal',
  'Korelasyon eşiği':'bu panel','Eşzamanlı açık pozisyon':'Risk limitleri › Maksimum pozisyon','Azami kaldıraç':'Risk limitleri › Kaldıraç',
  'VaR tavanı (95%, 1 gün)':'bu panel','Expected Shortfall (95%, 1 gün)':'bu panel','Trailing stop izni':'Ortak takip eden stop','Trailing stop mesafesi':'Ortak takip eden stop (ATR ×)',
  'Başabaşa taşıma eşiği':'Ortak takip eden stop (etkinleşme R)','Margin modu':'kural: İZOLE (sabit)','Likidasyon tamponu':'kural: stop–tasfiye tamponu ≥ %0,5',
  'Yüksek etkili olay öncesi bekleme':'Haber kapısı (EVENT_GATED_V1)','Yüksek etkili olay sonrası bekleme':'Haber kapısı (EVENT_GATED_V1)',
  'Büyük haber / düzenleme olayı veto':'Haber kapısı','Aynı varlığa ek giriş':'kural: kapalı (çift giriş önleme)',
  'Toparlanma risk katsayısı':'kural: azaltılmış mod (düşüş %3 → risk yarıya, %2 altı normal)',
  'Azami tek pozisyon büyüklüğü':'Risk limitleri › İşlem başı azami teminat (USDT)',
  'Dayanak varlık yoğunlaşması':'izleme: Risk gölge ölçümleri › BTC/endeks beta maruziyeti (limit değil)',
  'Yeni giriş izni':'Kill switch (açıkken yeni giriş yok, kapanış serbest)',
  'Asgari güven skoru':'Koordinatör › yeni pozisyon için asgari puan',
  'Asgari 24s işlem hacmi':'kural: evren = 24 sa hacimce ilk 100 coin',
  'Azami fiyat yaşı':'Koordinatör › sinyal azami yaşı',
  'Azami funding rate maruziyeti':'izleme: Risk gölge ölçümleri › funding/gün (limit değil)',
  'Azami pozisyon / teminat oranı':'Risk limitleri › Brüt nominal (× özsermaye)',
  'Asgari kapanan örneklem':'Quant Lab kapıları › işlem sayısı + canlı kapı ≥100 OOS işlem',
  'Asgari Profit Factor':'canlı kapı: maliyetli kâr faktörü ≥ 1,2',
  'Asgari Sharpe':'Quant Lab kapıları › DSR ≥ 0,95 + Sharpe iyileşmesi',
  'Azami Risk of Ruin':'izleme: Risk gölge ölçümleri › sermaye MC iflas olasılığı (limit değil)',
  'Ruin tanımı: sermaye kaybı':'kural: gölge MC iflas eşiği %50'};
function riskPolicyHtml(V){
  if(!V) return '<div class="panel"><h3>GENİŞLETİLMİŞ RİSK POLİTİKASI</h3><p class="mut">VERİ YOK — /api/risk/policy okunamadı</p></div>';
  const s=V.settings||{}, f=V.fields||{}, lv=V.live||{}, st=lv.state||V.state_file||{}, m=lv.metrics||{}, pf=m.portfolio||{};
  const pct=x=>x==null?'—':'%'+fmt(x,2);
  let h='<div class="panel"><h3>GENİŞLETİLMİŞ RİSK POLİTİKASI <span class="livetag">CANLI</span> <span class="pill '+({ON:'ok',SHADOW:'warn',OFF:'off'}[s.mode]||'off')+'">'+esc(s.mode||'—')+'</span>'+(V.error?' <span class="pill bad">dosya hatalı: '+esc(V.error)+'</span>':'')+'</h3>'+
    '<p class="mut" style="font-size:11.5px">Yalnız YENİ girişi engeller (kapanış, stop, kill switch etkilenmez); miktarı büyütmez. KAPALI varsayılan · GÖLGE: hesaplanır, "engellerdi" kaydı düşer, karar etkilenmez · AÇIK: engeller. Boş kutu = o kural kapalı. Değiştiren yalnız sensin; gevşetme not ister. '+esc(V.method||'')+'</p>'+
    '<div class="grid4" style="margin:8px 0"><div class="card"><div class="lbl">Haftalık kayıp</div><div class="val">'+pct(st.weekly_loss_pct)+'</div><div class="ctx">hafta '+esc(st.week_key||'—')+(lv.locks_active&&lv.locks_active.includes('WEEKLY_LOSS_LIMIT')?' · KİLİT':'')+'</div></div>'+
    '<div class="card"><div class="lbl">Aylık kayıp</div><div class="val">'+pct(st.monthly_loss_pct)+'</div><div class="ctx">ay '+esc(st.month_key||'—')+(lv.locks_active&&lv.locks_active.includes('MONTHLY_LOSS_LIMIT')?' · KİLİT':'')+'</div></div>'+
    '<div class="card"><div class="lbl">Portföy VaR (1g)</div><div class="val">'+(pf.status==='OK'?pct(pf.var_pct):esc(pf.status||'—'))+'</div><div class="ctx">'+(pf.status==='UNRATED'?'eksik: '+esc((pf.missing||[]).join(', ')||pf.why||''):'güven '+esc(s.var_confidence)+' · '+esc(pf.n??'—')+' mum')+'</div></div>'+
    '<div class="card"><div class="lbl">Portföy ES (1g)</div><div class="val">'+(pf.status==='OK'?pct(pf.es_pct):esc(pf.status||'—'))+'</div><div class="ctx">ölçüm '+(m.at_ms?when(m.at_ms):'— (mod KAPALI ya da bot kapalı)')+'</div></div></div>'+
    (V.live?'':'<p class="mut" style="font-size:11px">Canlı ölçüm yok: '+esc(V.live_why||'')+'</p>')+
    inRow('Mod','OFF / SHADOW / ON',selIn('nmP_mode',s.mode,V.modes||['OFF','SHADOW','ON']))+
    POL_ORDER.map(k=>{ const d=f[k]||{}; return inRow(esc(d.label||k),(d.nullable?'boş = kapalı · ':'')+esc(d.min)+'–'+esc(d.max),numIn('nmP_'+k,s[k],d.type==='int'?1:'any')); }).join('')+
    '<div class="togglerow"><span>Not (gevşetmede zorunlu)</span><span><input id="nmP_note" style="width:260px"></span></div>'+
    '<button class="btn" onclick="nmSavePolicy()">Politikayı kaydet (gerçek)</button><div id="nmPMsg" style="margin-top:8px"></div>'+
    '<p class="mut" style="font-size:11px">Sürüm '+esc(V.version??0)+' · '+esc(V.by||'—')+(V.updated_at_ms?' · '+when(V.updated_at_ms):'')+'</p>';
  const hist=V.history||[];
  if(hist.length) h+='<details><summary class="mut" style="font-size:11.5px;cursor:pointer">Politika geçmişi</summary>'+hist.slice().reverse().map(x=>'<div class="togglerow"><span>'+when(x.at_ms)+' · '+esc(x.by)+'</span><span class="mut" style="font-size:11.5px">'+(x.changes||[]).map(c=>esc(c.field)+' '+esc(c.old)+'→'+esc(c.new)+' ('+esc(c.direction)+')').join(', ')+(x.note?' · '+esc(x.note):'')+'</span></div>').join('')+'</details>';
  const rows=(typeof RISK_SECTIONS!=='undefined'?RISK_SECTIONS:[]).flatMap(sec=>sec.rows.map(r=>[sec.title,r[0]]));
  if(rows.length) h+='<details style="margin-top:6px"><summary class="mut" style="font-size:11.5px;cursor:pointer">Prototip risk alanları → gerçek ayar ('+rows.length+')</summary>'+
    rows.map(([t,n])=>'<div class="togglerow"><span class="mut" style="font-size:11.5px">'+esc(t)+' › '+esc(n)+'</span><span style="font-size:11.5px">'+esc(PROTO_MAP[n]||'—')+'</span></div>').join('')+
    '<p class="mut" style="font-size:11px">Karşılığı olmayan prototip alanları kullanıcı kararıyla kaldırıldı (26.12.2026).</p></details>';
  return h+'</div>';
}
window.nmSavePolicy=async()=>{ const V=(NM_RISK||{}).pol||{}, f=V.fields||{}, b={mode:document.getElementById('nmP_mode').value};
  for(const k of POL_ORDER){ const e=document.getElementById('nmP_'+k); if(!e) continue; const t=e.value.trim();
    if(t===''){ if((f[k]||{}).nullable) b[k]=null; } else b[k]=Number(t); }
  const note=document.getElementById('nmP_note').value.trim();
  if(!confirm('Genişletilmiş risk politikası GERÇEKTEN kaydedilsin mi? (mod '+b.mode+')')) return;
  const r=await postJSON('/api/risk/policy',{settings:b,note,confirm:true}); const m=document.getElementById('nmPMsg');
  if(!r.ok){ if(m) m.innerHTML='<div class="callout" style="color:var(--bad)">'+esc((r.data&&r.data.error)||('HTTP '+r.status))+'</div>'; return; }
  RISK_PANEL_PROMISE=null; await renderRisk(); const m2=document.getElementById('nmPMsg'); if(m2) m2.innerHTML='<div class="callout" style="color:var(--good)">Politika kaydedildi ('+((r.data&&r.data.changes)||[]).length+' değişiklik).</div>'; };
/* RISK gölge ölçümleri (risk/shadow.py; RISK-001 kovaryans, RISK-004 MC/bootstrap, RISK-006 beta/funding/tasfiye/stres) — karar yolu okumaz */
function riskShadowHtml(V){
  if(!V) return '<div class="panel"><h3>RİSK GÖLGE ÖLÇÜMLERİ</h3><p class="mut">VERİ YOK — /api/risk/shadow okunamadı</p></div>';
  const on=!!(V.settings&&V.settings.enabled), L=V.latest||{}, pct=x=>x==null?'—':'%'+fmt(x,2);
  const un=o=>!o?'—':o.status&&o.status!=='OK'&&o.status!=='PARTIAL'?'<span class="pill off">'+esc(o.status)+'</span> <span class="mut" style="font-size:11px">'+esc(o.why||(o.missing||[]).join(', ')||'')+'</span>':null;
  let h='<div class="panel"><h3>RİSK GÖLGE ÖLÇÜMLERİ <span class="livetag">CANLI</span> <span class="pill '+(on?'warn':'off')+'">'+(on?'GÖLGE AÇIK':'KAPALI')+'</span>'+(V.error?' <span class="pill bad">'+esc(V.error)+'</span>':'')+'</h3>'+
    '<p class="mut" style="font-size:11.5px">RISK-001 kovaryans (klasik / EWMA / Ledoit-Wolf) · RISK-004 Monte Carlo + block bootstrap · RISK-005 Fractional Kelly ve risk bütçesi red özeti · RISK-006 BTC/ETH/piyasa endeksi betası, funding, tasfiye mesafesi, stres (BTC, ETH, endeks şokları). Emir, risk motoru ve genişletilmiş politika bu ölçümleri OKUMAZ. Açıkken her 15m kapanışında hesaplanır; eksik veri UNRATED.</p>'+
    inRow('Gölge ölçüm','kapalı (varsayılan) · açık = her 15m kapanışında hesapla, kaydet',boolIn('nmS_enabled',on))+
    '<button class="btn" onclick="nmSaveShadow()">Gölge ölçümü kaydet (gerçek)</button> <button class="btn ghost" onclick="nmRunShadow()">Şimdi hesapla</button><div id="nmSMsg" style="margin-top:8px"></div>';
  if(!L.at_ms) return h+'<p class="mut" style="font-size:12px">VERİ YOK — henüz ölçüm yok.</p></div>';
  if(L.status!=='OK') return h+'<p class="mut">'+un(L)+'</p></div>';
  const cv=L.covariance||{}, pf=L.portfolio||{}, cp=L.capital||{}, bt=L.beta||{}, fd=L.funding||{}, lq=L.liquidation||{}, sx=L.stress||{};
  const b95=(pf.bootstrap||{})['0.95']||{}, m95=(pf.monte_carlo||{})['0.95']||{}, dd=((cp.methods||{}).block||{}).max_drawdown_pct||{};
  h+='<div class="grid4" style="margin:8px 0"><div class="card"><div class="lbl">Bootstrap VaR/ES 95 (1g)</div><div class="val">'+(un(pf)||pct(b95.var_pct)+' / '+pct(b95.es_pct))+'</div><div class="ctx">'+esc(pf.note||((pf.sims||'—')+' benzetim · '+(pf.block_bars||'—')+' bar blok'))+'</div></div>'+
    '<div class="card"><div class="lbl">MC VaR/ES 95 (Ledoit-Wolf)</div><div class="val">'+(un(pf)||pct(m95.var_pct)+' / '+pct(m95.es_pct))+'</div><div class="ctx">çok değişkenli normal</div></div>'+
    '<div class="card"><div class="lbl">Sermaye düşüşü p95 (blok)</div><div class="val">'+(un(cp)||pct(dd.p95))+'</div><div class="ctx">'+esc(cp.n??'—')+' kapanmış işlem</div></div>'+
    '<div class="card"><div class="lbl">En yakın tasfiye</div><div class="val">'+(un(lq)||pct(lq.min_distance_pct))+'</div><div class="ctx">funding/gün '+(fd.total_usdt_day==null?esc(fd.status||'—'):fmtUsd(fd.total_usdt_day))+'</div></div></div>';
  const est=cv.estimators||{};
  h+='<h4 style="margin:10px 0 4px">Kovaryans tahmincileri (1 gün)</h4>'+(un(cv)||'<table class="newstable" style="font-size:11.5px"><thead><tr><th>Tahminci</th><th>Portföy σ</th><th>Parametrik VaR95</th></tr></thead><tbody>'+
    Object.keys(est).map(k=>'<tr><td>'+esc(k)+(k==='ledoit_wolf'&&cv.shrinkage!=null?' (büzülme '+fmt(cv.shrinkage,3)+')':'')+'</td><td>'+(est[k].status==='OK'?pct(est[k].portfolio_sigma_1d_pct):'—')+'</td><td>'+(est[k].status==='OK'?pct(est[k].var95_param_1d_pct):'—')+'</td></tr>').join('')+'</tbody></table>'+
    '<p class="mut" style="font-size:11px">'+esc(cv.n)+' ortak 15m mum · '+esc((cv.symbols||[]).join(', '))+'</p>');
  const bp=bt.portfolio||{};
  const ix=L.index||{}, FL={BTCUSDT:'BTC',ETHUSDT:'ETH',INDEX:'Piyasa endeksi'};
  h+='<h4 style="margin:10px 0 4px">Beta maruziyeti</h4>'+(un(bt)||['BTCUSDT','ETHUSDT','INDEX'].map(m=>'<div class="togglerow"><span>'+FL[m]+' beta ağırlıklı</span><span class="num">'+(bp[m]&&bp[m].status?esc(bp[m].status):bp[m]?fmtUsd(bp[m].beta_exposure_usdt)+' · '+pct(bp[m].beta_exposure_pct):'—')+'</span></div>').join('')+
    '<p class="mut" style="font-size:11px">Endeks: taranan evrenin eşit ağırlıklı 15m getirisi · '+(ix.status==='OK'?esc(ix.members)+' üye, '+esc(ix.bars)+' çubuk (üyelerin <%80\'i olan '+esc(ix.dropped_bars)+' çubuk atlandı)':esc(ix.status||'—')+' '+esc(ix.why||''))+'</p>');
  const kl=L.kelly||{}, vs=kl.vs_setting||{}, bg=L.budget||{}, kb=kl.boot||{};
  h+='<h4 style="margin:10px 0 4px">Fractional Kelly (RISK-005)</h4>'+(un(kl)||'<div class="grid4" style="margin:4px 0">'+
    '<div class="card"><div class="lbl">Tam Kelly</div><div class="val">'+pct(kl.full_pct)+'</div><div class="ctx">sürekli yaklaşım '+pct(kl.continuous_pct)+'</div></div>'+
    '<div class="card"><div class="lbl">Çeyrek / yarım Kelly</div><div class="val">'+pct(kl.quarter_pct)+' / '+pct(kl.half_pct)+'</div><div class="ctx">okunacak sayı çeyrek Kelly</div></div>'+
    '<div class="card"><div class="lbl">Muhafazakâr alt sınır</div><div class="val">'+pct(kl.lower_bound_pct)+'</div><div class="ctx">'+(kb.lo_pct==null?esc(kb.why||'—'):'%5–95: '+pct(kb.lo_pct)+' – '+pct(kb.hi_pct))+'</div></div>'+
    '<div class="card"><div class="lbl">Kayıtlı risk ayarın</div><div class="val">'+pct(vs.current_pct)+'</div><div class="ctx">'+esc(vs.where||vs.why||'—')+'</div></div></div>'+
    '<div class="togglerow"><span>İşlem · kazanma · beklenti</span><span class="num">'+esc(kl.n)+' · '+pct((kl.win_rate||0)*100)+' · '+fmt(kl.expectancy_r,3)+'R</span></div>'+
    '<div class="togglerow"><span>Ortalama kazanç / kayıp (R) · ödeme oranı</span><span class="num">'+fmt(kl.avg_win_r,2)+' / '+fmt(kl.avg_loss_r,2)+' · '+fmt(kl.payoff,2)+'</span></div>'+
    '<p class="mut" style="font-size:11px">R katsayısı = gerçekleşen net ÷ işlem açılırken ayrılan risk. '+esc((kl.r_data||{}).why||'planlanan riski olan her işlem sayıldı')+(kl.note?' · <b>'+esc(kl.note)+'</b>':'')+' · Risk yüzdesini yalnız sen değiştirirsin (Risk › Limitler); bot bu ölçümden ayar değiştirmez.</p>');
  h+='<h4 style="margin:10px 0 4px">Risk bütçesi ne engelliyor (RISK-005)</h4>'+(un(bg)||'<table class="newstable" style="font-size:11.5px"><thead><tr><th>Red gerekçesi</th><th>Sayı</th><th>Kararların %\'si</th></tr></thead><tbody>'+
    Object.keys(bg.reasons||{}).map(k=>'<tr><td>'+esc((bg.reasons[k]||{}).label||k)+'</td><td>'+esc(bg.reasons[k].count)+'</td><td>'+pct(bg.reasons[k].pct)+'</td></tr>').join('')+'</tbody></table>'+
    '<p class="mut" style="font-size:11px">Son '+esc(bg.window_days)+' gün · '+esc(bg.decisions)+' risk kararı, '+esc(bg.approved)+' onay ('+pct(bg.approved_pct)+') · risk motorunun kendi kayıtları, yeni kural kurulmadı.</p>');
  h+='<h4 style="margin:10px 0 4px">Stres senaryoları</h4><table class="newstable" style="font-size:11.5px"><thead><tr><th>Senaryo</th><th>K/Z</th><th>% özsermaye</th><th>Tasfiye</th></tr></thead><tbody>'+
    (sx.scenarios||[]).map(r=>'<tr><td>'+esc(r.scenario)+'</td><td>'+fmtUsd(r.pnl_usdt)+'</td><td>'+pct(r.pnl_pct)+'</td><td>'+(r.liquidated==null?'—':r.liquidated.length?'<span class="pill bad">'+esc(r.liquidated.join(', '))+'</span>':'yok')+'</td></tr>').join('')+'</tbody></table>'+
    '<p class="mut" style="font-size:11px">'+esc(sx.method||'')+(sx.beta_unknown&&sx.beta_unknown.length?' · beta bilinmiyor: '+esc(sx.beta_unknown.join(', ')):'')+' · ölçüm '+when(L.at_ms)+'</p>';
  return h+'</div>';
}
window.nmSaveShadow=()=>saveTo('/api/risk/shadow',{enabled:v('nmS_enabled')},'nmSMsg','Risk gölge ölçümü');
window.nmRunShadow=async()=>{ const m=document.getElementById('nmSMsg'); if(m) m.innerHTML='<p class="mut">Hesaplanıyor…</p>';
  const r=await postJSON('/api/risk/shadow',{run:true});
  if(!r.ok||!(r.data&&r.data.run&&r.data.run.ran)){ if(m) m.innerHTML='<div class="callout" style="color:var(--bad)">'+esc((r.data&&(r.data.error||(r.data.run&&(r.data.run.error||r.data.run.note))))||('HTTP '+r.status))+'</div>'; return; }
  RISK_PANEL_PROMISE=null; await renderRisk(); };
window.renderRisk=async function(){
  const el=document.getElementById('riskBody'); if(!el) return;
  if(!NM_RISK) el.innerHTML='<p class="mut">Yükleniyor…</p>';
  await loadRiskReal(); el.innerHTML=riskRealHtml();
};
function v(id){ const e=document.getElementById(id); if(!e) return undefined; if(e.tagName==='SELECT'&&(e.value==='true'||e.value==='false')) return e.value==='true'; if(e.type==='number') return e.value===''?undefined:Number(e.value); return e.value; }
async function saveTo(url,body,msgId,what){
  if(!confirm(what+' GERÇEKTEN kaydedilsin mi? Bot yeni değeri birkaç saniye içinde kullanır.')) return;
  const r=await postJSON(url,body); const m=document.getElementById(msgId);
  if(!r.ok){ if(m) m.innerHTML='<div class="callout" style="color:var(--bad)">'+esc((r.data&&(r.data.error))||('HTTP '+r.status))+'</div>'; return; }
  RISK_PANEL_PROMISE=null; await renderRisk(); const m2=document.getElementById(msgId); if(m2) m2.innerHTML='<div class="callout" style="color:var(--good)">'+what+' kaydedildi.</div>';
}
window.nmSaveGuards=()=>{ const s={}; GUARD_FIELDS.forEach(([k])=>{ const x=v('nmG_'+k); if(x!==undefined) s[k]=x; }); saveTo('/api/risk/entry-guards',{settings:s},'nmGMsg','Giriş korumaları'); };
window.nmSaveTrail=()=>{ const g={}; ['enabled','activation_r','atr_mult','atr_period'].forEach(k=>{ const x=v('nmT_'+k); if(x!==undefined) g[k]=x; }); saveTo('/api/trailing',{general:g},'nmTMsg','Takip stopu'); };
window.nmSaveModes=()=>saveTo('/api/modes',{modes:{operator_confirm:v('nmM_operator_confirm'),external_policy:v('nmM_external_policy'),multileg_enabled:v('nmM_multileg_enabled')}},'nmMMsg','Çalışma modları');

/* ---------------- Ana Sayfa: ajan şeridi gerçek ---------------- */
window.renderAgents=async function(){
  const row=document.getElementById('agentRow'); if(!row) return;
  const [h,risk,st,co,nw]=await Promise.all([fetchJSON('/api/health'),getRiskPanelReal(),fetchJSON('/api/strategies'),fetchJSON('/api/coordinator'),fetchJSON('/api/news/summary')]);
  const c=n=>h&&h.checks?h.checks.find(x=>x.name===n):null;
  const col=s=>({OK:'var(--good)',WARN:'var(--warn)',FAIL:'var(--bad)'}[s]||'var(--mut)');
  const ag=[['Veri',(c('WebSocket bağlantıları')||{}).state,(c('WebSocket bağlantıları')||{}).detail],
    ['Haber',nw?(nw.mode==='OFF'?null:(/^YOK/.test(nw.news_source||'')?'WARN':'OK')):null,nw?('kapı '+nw.mode+(/^YOK/.test(nw.news_source||'')?' · kaynak yok':'')):'veri yok'],
    ['Strateji',st?(st.settings_load_error?'FAIL':(st.host&&st.host.running?'OK':'WARN')):null,st?(st.host&&st.host.running?'çalışıyor':'strateji çalışmıyor'):'veri yok'],
    ['Risk',risk&&risk.state==='OK'?((risk.entry_block_reasons||[]).length?'WARN':'OK'):null,risk?((risk.entry_block_reasons||[]).join(', ')||'giriş serbest'):'veri yok'],
    ['Yürütme',(c('işlem mutabakatı')||{}).state,(c('işlem mutabakatı')||{}).detail],
    ['Orkestratör',co?((co.config_problems||[]).length?'FAIL':'OK'):null,co?co.mode:'veri yok']];
  row.innerHTML=ag.map(a=>'<div class="agentchip" title="'+esc(a[0]+': '+(a[2]||a[1]||'UNKNOWN'))+'"><i style="background:'+col(a[1])+'"></i>'+a[0]+(a[1]==='PENDING'?' · '+a[2]:(!a[1]?' · UNKNOWN':''))+'</div>').join('');
};

/* ---------------- üst çubuk (UI-18) ---------------- */
async function topbar(){
  const t0=performance.now();
  const [app,h,sys]=await Promise.all([fetchJSON('/api/app'),fetchJSON('/api/health'),fetchJSON('/api/system')]);
  const ms=Math.round(performance.now()-t0);
  const cd=document.getElementById('connDot');
  if(cd){ const st=!app?'FAIL':(h?h.state:'UNKNOWN'); const dc={OK:'g',WARN:'y',FAIL:'r'}[st]||'y';
    cd.innerHTML='<span class="dot '+dc+'"></span><span class="tip"><b>Bot Bağlantısı <span class="livetag" style="margin-left:4px">CANLI</span></b>'+
      '<div class="r1"><span>Borsa</span><span>'+(app?'Binance Demo':'—')+'</span></div><div class="r1"><span>UI sunucusu</span><span>'+(app?'bağlı':'VERİ YOK')+'</span></div>'+
      '<div class="r1"><span>Bot</span><span>'+(app?esc(app.services.bot):'—')+'</span></div><div class="r1"><span>Sağlık</span><span>'+esc(h?h.state:'UNKNOWN')+'</span></div>'+
      '<div class="r1"><span>Gecikme (UI)</span><span>'+(app?ms+' ms':'—')+'</span></div><div class="r1"><span>Son senkron</span><span>'+(app?new Date().toLocaleTimeString('tr-TR'):'—')+'</span></div></span>'; }
  const rd=document.getElementById('resDot');
  if(rd){ const p=x=>x==null?'—':'%'+Math.round(x); const hi=sys&&Math.max(sys.cpu_pct||0,sys.ram_pct||0)>85;
    rd.innerHTML='<span class="dot '+(!sys?'y':hi?'r':'g')+'"></span><span class="tip"><b>Bilgisayar Kullanımı <span class="livetag" style="margin-left:4px">'+(sys?'CANLI':'VERİ YOK')+'</span></b>'+
      '<div class="r1"><span>CPU</span><span>'+p(sys&&sys.cpu_pct)+'</span></div><div class="r1"><span>RAM</span><span>'+p(sys&&sys.ram_pct)+'</span></div>'+
      '<div class="r1"><span>GPU</span><span>'+p(sys&&sys.gpu_pct)+'</span></div><div class="r1"><span>Disk</span><span>'+p(sys&&sys.disk_pct)+'</span></div></span>'; }
}
window.nmTopbar=topbar;
function clearCaches(){ try{ CLOSED_TRADES_PROMISE=null; RISK_PANEL_PROMISE=null; STRAT_ROSTER_PROMISE=null; KONTROL_REAL_PROMISE=null;
  JOURNAL_REAL_RAW=null; PANO_REAL_LOADED=false; CAL_REAL_LOADED=false; NM_RISK=null; }catch(e){} }
window.doSync=async function(){
  const b=(window.event&&window.event.target)||document.querySelector('.gbtn[onclick="doSync()"]'); const old=b?b.textContent:'';
  if(b) b.textContent='⟳ Senkronize ediliyor…';
  clearCaches(); await topbar();
  const a=document.querySelector('#side nav a.on'); if(a) a.click(); else renderPano();
  if(b) b.textContent=old;
};
/* Set 1R: 1R = özsermaye × işlem riski %; kaydet = risk_per_trade_pct değişikliği (önizleme + onay) */
window.saveOneR=async function(){
  const usd=parseFloat(document.getElementById('oneRInput').value);
  const risk=await getRiskPanelReal();
  if(!risk||risk.equity==null){ alert('Özsermaye bilinmiyor (bot/yürütme durumu yok) — 1R ayarlanamaz.'); return; }
  if(!(usd>0)){ alert('Geçerli bir tutar girin.'); return; }
  const pct=+(usd/risk.equity*100).toFixed(4);
  const pv=await postJSON('/api/risk/limits/preview',{env:'BINANCE_DEMO',risk_per_trade_pct:pct});
  if(!pv.ok){ alert('Reddedildi: '+((pv.data&&pv.data.error)||pv.status)); return; }
  if(!pv.data.changes.length){ closeModal('m1r'); return; }
  let body={env:'BINANCE_DEMO',risk_per_trade_pct:pct};
  if(pv.data.increase){ const note=prompt('1R artışı: işlem riski %'+pct+' olacak. Neden (zorunlu):'); if(!note) return; body={...body,confirm:true,note}; }
  if(!confirm('1R = $'+usd+' (işlem başı risk %'+pct+') GERÇEKTEN kaydedilsin mi?')) return;
  if(!body.note) body.note='Set 1R (arayüz)';
  const r=await postJSON('/api/risk/limits',body);
  if(!r.ok){ alert('Kaydedilemedi: '+((r.data&&r.data.error)||r.status)); return; }
  closeModal('m1r'); clearCaches(); renderPano();
};
async function prefillOneR(){
  const inp=document.getElementById('oneRInput'); if(!inp) return;
  const risk=await getRiskPanelReal(); const r1=riskUsdtPerTrade(risk);
  inp.value=r1!=null?r1.toFixed(2):''; inp.placeholder=r1==null?'özsermaye bilinmiyor':'';
  const m=document.getElementById('modal-m1r'); if(m&&!m.querySelector('.nm-1r')){ const p=document.createElement('p'); p.className='mut nm-1r'; p.style.fontSize='11px';
    p.textContent='Gerçek 1R = özsermaye × işlem başı risk %. Kaydetmek risk_per_trade_pct\'yi değiştirir (Ayarlar › Protection ile aynı kural).'; inp.after(p); }
}
const _om=window.openModal; window.openModal=function(id){ _om(id); if(id==='m1r') prefillOneR(); };

/* Ara (⌘K): ekranlar + sembol */
function searchOpen(){
  let m=document.getElementById('nmSearch');
  if(!m){ m=document.createElement('div'); m.id='nmSearch'; m.className='modal'; m.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.35);display:flex;align-items:flex-start;justify-content:center;padding-top:12vh;z-index:200';
    m.innerHTML='<div class="panel" style="width:min(520px,92vw)"><input id="nmSearchIn" placeholder="Ekran ya da sembol ara… (Enter)" style="width:100%;border:1px solid var(--line);border-radius:8px;padding:10px;background:var(--panel2);color:var(--ink);font:inherit"><div id="nmSearchRes" style="margin-top:8px;max-height:50vh;overflow:auto"></div></div>';
    document.body.appendChild(m); m.addEventListener('click',e=>{ if(e.target===m) m.remove(); });
    const inp=m.querySelector('#nmSearchIn'); inp.addEventListener('input',searchRender); inp.addEventListener('keydown',e=>{ if(e.key==='Enter'){ const f=m.querySelector('[data-go]'); if(f) f.click(); } if(e.key==='Escape') m.remove(); }); }
  setTimeout(()=>{ const i=document.getElementById('nmSearchIn'); if(i){ i.focus(); searchRender(); } },0);
}
function searchRender(){
  const q=(document.getElementById('nmSearchIn').value||'').toLowerCase();
  const navs=[...document.querySelectorAll('#side nav a[data-go]')].map(a=>({go:a.dataset.go,t:(a.querySelector('.lbl')||a).textContent.trim()}))
    .filter((x,i,arr)=>arr.findIndex(y=>y.go===x.go)===i).filter(x=>!q||x.t.toLowerCase().includes(q));
  const syms=((typeof JOURNAL_REAL_RAW!=='undefined'&&JOURNAL_REAL_RAW)||REAL_TRADES_VIEW||[]).map(t=>t.symbol||t.sym).filter((s,i,a)=>s&&a.indexOf(s)===i&&(!q||s.toLowerCase().includes(q))).slice(0,8);
  document.getElementById('nmSearchRes').innerHTML=navs.map(x=>'<div class="togglerow" style="cursor:pointer" data-go="'+x.go+'" onclick="document.getElementById(\'nmSearch\').remove();goNav(\''+x.go+'\')"><span>'+esc(x.t)+'</span><span class="mut">ekran</span></div>').join('')+
    syms.map(s=>'<div class="togglerow" style="cursor:pointer" data-go="islemler" onclick="document.getElementById(\'nmSearch\').remove();goNav(\'islemler\');setTimeout(()=>{const b=document.querySelector(\'#jSym button[data-v=&quot;'+s+'&quot;]\'); if(b) b.click();},400)"><span>'+esc(s)+'</span><span class="mut">işlemler</span></div>').join('')||'<p class="mut">Sonuç yok</p>';
}
window.nmSearchOpen=searchOpen;

/* ---------------- açılış ---------------- */
function boot(){
  const bar=document.querySelector('.sample-bar');
  if(bar){ bar.textContent='N-Memobot · BINANCE DEMO · LIVE kilitli — "BEKLİYOR · faz" etiketli alanlar sonraki fazlarda bağlanır; örnek veri gösterilmez.'; bar.style.background='var(--soft)'; bar.style.color='var(--ink)'; }
  const sr=document.querySelector('#top .srch'); if(sr){ sr.style.cursor='pointer'; sr.setAttribute('role','button'); sr.addEventListener('click',searchOpen); }
  document.addEventListener('keydown',e=>{ if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){ e.preventDefault(); searchOpen(); } });
  const brand=document.querySelector('#side .brand span'); if(brand) brand.textContent='N-MEMOBOT · N6';
  const va=document.querySelector('#side nav a[data-go="veri"]'); if(va) va.addEventListener('click',()=>renderVeri());
  applyLook(); applyRefresh();
  topbar(); setInterval(topbar,15000);
  renderAgents();
}
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot); else boot();
})();
