/* N-Memobot N6 köprüsü — UI-V2 prototipinin (ui/v2.html @ fde4a57) üstüne yüklenir; prototip dosyası en az değişir.
   Kurallar: örnek veri gösterilmez; gerçek karşılığı olmayan her öğe 'BEKLİYOR · faz' der (ui_inventory.json);
   veri yoksa '—' / 'VERİ YOK' / 'UNKNOWN'. Yazma işlemleri onay adımlı (prompt/confirm). Durdurma anahtarı asla
   otomatik doldurulmaz. Fonksiyonlar window.X = ... ile değiştirilir (orijinal önce saklanır). */
(function(){
'use strict';
const O={};                                   // orijinaller
['fetchJSON','renderAgents','renderEqEdge','renderSeason','renderFees','renderDashTiming','renderPerfTimingReal',
 'renderNews','renderBildirimler','renderAyarlar','renderRisk','kontrolRealEval','hcCls','hcLbl','renderBtManuelReal',
 'stratRealGroupItems','ayarConnectionsReal','renderPanoReal','saveOneR','doSync','kontrolRealNodeCard'].forEach(k=>{ O[k]=window[k]; });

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
const QL=[['renderQlOverview','scr-ql-overview','Quant Lab · Genel Bakış'],['renderQlFactors','scr-ql-factors','Quant Lab · Faktörler'],
  ['renderQlOpt','scr-ql-opt','Quant Lab · Optimizasyon'],['renderQlValidate','scr-ql-validate','Quant Lab · Doğrulama'],
  ['renderQlLearn','scr-ql-learn','Quant Lab · Öğrenme'],['renderQlRegistry','scr-ql-registry','Quant Lab · Model Registry']];
QL.forEach(([fn,id,t])=>{ window[fn]=function(){ pendingScreen(id,t,'RES + REP-001/002 (UI-14)',
  'Champion–challenger, model registry ve doğrulama sonuçları RES/VAL/ML/REP fazlarında üretilecek. Ekranın statik mi kısmen gerçek mi olacağı kullanıcı kararı (UIV2_PLAN D).'); }; });
window.renderBtAuto=function(){ pendingScreen('scr-backtest-auto','Otomatik Backtest','N5-03/04 + AUTO',
  'Optuna optimizasyonu, güven kapıları ve otomatik yeniden koşu kuyruğu henüz yok. Elle backtest: Backtest › Manuel (gerçek).'); };
window.renderRaporReal=function(){ pendingScreen('scr-rapor','Rapor Merkezi','N7-01',
  'Günlük/haftalık e-posta raporu N-Memobot\'ta henüz yok (eski botta vardı; N7-01 ile taşınacak).'); };
window.renderLibList=async function(){
  const v=await fetchJSON('/api/stats/models');
  let tbl='<p class="mut" style="font-size:12px;margin-top:10px">Model kataloğu okunamadı — VERİ YOK</p>';
  if(v&&v.models){
    tbl='<div style="overflow-x:auto;margin-top:12px"><table class="newstable" style="font-size:11.5px;min-width:520px"><thead><tr><th>Kimlik</th><th>Model</th><th>Uygulama</th><th>Çalışıyor</th></tr></thead><tbody>'+
      v.models.map(m=>'<tr><td>'+esc(m.id||m.model_id)+'</td><td>'+esc(m.name)+'</td><td>'+esc(m.implementation_status||m.status||'—')+'</td><td>'+((m.running||m.enabled)?'evet':'hayır')+'</td></tr>').join('')+
      '</tbody></table></div><p class="mut" style="font-size:11px;margin-top:6px">Katalog gerçek ('+esc(v.library_version||'statlib')+'); hiçbir model karar vermez (OBSERVE/SHADOW kuralı).</p>';
  }
  pendingScreen('scr-istatistik','İstatistik Kütüphanesi','RES (UI-13)',
    'Model durum paneli (çalışan modeller, gölge çıktıları, ekonomik doğrulama) RES-001/002/008 ile gelecek. Aşağıdaki katalog gerçektir.',tbl);
};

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
    p.outerHTML=pendingPanel('Haber Penceresi İçi / Dışı','N4-09 / NEWS','Haber/olay etiketlemesi haber ajanıyla gelecek; örnek değer gösterilmez.'); });
};

/* Haberler: oturum saati + performansı gerçek; makro takvim tablosu BEKLİYOR */
window.renderNews=function(){
  if(SESS_REAL_LOADED) renderSessionPerfReal(); else loadSessionPerfReal();
  const cal=document.querySelector('#scr-haberler .newscal');
  if(cal&&!cal.dataset.nm){ cal.dataset.nm='1'; cal.outerHTML=pendingPanel('Haber & Ekonomik Takvim','N4-09 / NEWS',
    'Makro takvim ve sembol haberleri haber ajanı (EVENT_GATED_V1) ile gelecek. Örnek takvim kaldırıldı.'); }
  const sub=document.querySelector('#scr-haberler p.sub'); if(sub) sub.innerHTML='Oturum saati ve oturum performansı gerçek · haber takvimi '+pendTag('N4-09');
};

/* Bildirimler: sağlık tabanlı uyarılar gerçek; kanal/olay tercihleri BEKLİYOR (N7-01 + REP-005) */
window.renderBildirimler=function(){
  const sec=document.getElementById('scr-bildirimler'); if(!sec) return;
  sec.innerHTML='<h2 style="font-size:22px;margin:0">Bildirimler</h2><p class="mut" style="font-size:12.5px;margin:4px 0 16px">Sağlık tabanlı uyarılar gerçek · gönderim kanalları sonraki fazda</p>'+
    '<div class="panel" style="margin-bottom:14px"><h3 style="margin-bottom:8px">Gerçek Uyarılar · Sağlık Tabanlı <span class="livetag">CANLI</span></h3><div id="bildHealthReal"><p class="mut" style="font-size:12.5px">Yükleniyor…</p></div></div>'+
    pendingPanel('Telegram / Chrome kanalları, olay ve içerik tercihleri','N7-01 + REP-005',
      'Gönderim motoru (Telegram) N7-01, onay adayı/drift uyarıları REP-005 ile gelecek. Yukarıdaki liste "şimdi olsa bildirim giderdi" öngörüsüdür.');
  if(typeof renderBildHealthReal==='function') renderBildHealthReal();
};

/* Ayarlar: Backup / Appearance / Sistem tercihleri kapsam onayı bekliyor (UI-15) */
window.ayarBackup=()=>pendingPanel('Backup · Yedekleme','UI-15 (kullanıcı kapsamı)','Günlük yedek N0-07 ile çalışıyor (nmemobot yedekle); arayüzde gösterim kapsamı kullanıcı onayı bekliyor.');
window.ayarAppearance=()=>pendingPanel('Appearance','UI-15 (kullanıcı kapsamı)','Tema değiştirme üst çubuktaki ◐ düğmesiyle gerçek; ayrıntılı görünüm ayarları kapsam onayı bekliyor.');
window.ayarSistem=()=>pendingPanel('Sistem tercihleri','UI-15 (kullanıcı kapsamı)','Kapsam kullanıcı onayı bekliyor.');

/* Connections: bekleyen fazlar + Demo anahtar girişi (yalnız bu bilgisayar) */
window.ayarConnectionsReal=async function(){
  await O.ayarConnectionsReal();
  const body=document.getElementById('ayarConnBody'); if(!body) return;
  body.querySelectorAll('.panel').forEach(p=>{
    const h=p.querySelector('h3'); if(!h) return; const t=h.textContent;
    const map={'Bulut':['N7-02','Bulut senkronu (GitHub) N7-02 ile gelecek.'],'Telegram':['N7-01','Telegram bildirimi N7-01 ile gelecek.'],
      'Haber':['N4-09 / NEWS','Haber kaynakları haber ajanıyla gelecek.'],'Rapor E-postası':['N7-01','E-posta raporu N7-01 ile gelecek.']};
    Object.keys(map).forEach(k=>{ if(t.indexOf(k)===0) p.outerHTML=pendingPanel(t,map[k][0],map[k][1]); });
  });
  const form=document.createElement('div');
  form.innerHTML='<div class="panel" style="margin-bottom:12px"><h3>Binance Demo anahtarı gir / değiştir</h3>'+
    '<p class="mut" style="font-size:11.5px">Yalnız bu bilgisayardan (127.0.0.1) kaydedilir; Windows DPAPI ile şifrelenir, hiçbir ekranda geri gösterilmez. Bot yeniden başlatılınca kullanılır.</p>'+
    '<input id="nmKey" type="password" autocomplete="off" placeholder="API Key" style="width:100%;margin:6px 0;border:1px solid var(--line);border-radius:8px;padding:8px;background:var(--panel2);color:var(--ink)">'+
    '<input id="nmSec" type="password" autocomplete="off" placeholder="Secret Key" style="width:100%;margin:6px 0;border:1px solid var(--line);border-radius:8px;padding:8px;background:var(--panel2);color:var(--ink)">'+
    '<button class="btn" onclick="nmSaveKey()">Anahtarı kaydet (gerçek)</button><div id="nmKeyMsg" style="margin-top:8px"></div></div>';
  body.appendChild(form.firstChild);
};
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
  lock('input[onchange*="proof_desk"]','VAL');
  if(window.BT_REAL_DRAFT){ Object.assign(BT_REAL_DRAFT,{slippage_bps:0,include_slippage:false,trailing_compare:false,proof_desk:false}); }
};

/* ---------------- Kontrol: faz bekleyen düğümler ---------------- */
const NODE_PH={'haber-ajan':['/api/news/summary','N4-09 / NEWS'],'mail-tg':['/api/reports','N7-01'],
  'local-cloud':['/api/cloud/status','N7-02'],'bilimsel-dogrula':['/api/tuning/status','N5-03 / AUTO'],
  'raporlama':['/api/reports','N7-01'],'piyasa-rejimi':[null,'REG'],'istatistik-kut':[null,'RES (katalog gerçek)']};
window.kontrolRealEval=function(id,d){
  const ph=NODE_PH[id];
  if(ph && (ph[0]===null ? (id==='piyasa-rejimi') : NM_PENDING[ph[0]]))
    return {state:'PENDING',rows:[['Durum','BEKLİYOR · '+ph[1]],['Not','Bu bileşen N-Memobot\'ta henüz yok; sahte durum gösterilmez.']]};
  const ev=O.kontrolRealEval(id,d);
  if(id==='istatistik-kut'&&ev.state!=='UNKNOWN') ev.rows.push(['Faz','canlı model çalıştırma RES fazında']);
  return ev;
};
window.hcCls=s=>s==='PENDING'?'off':O.hcCls(s);
window.hcLbl=s=>s==='PENDING'?'BEKLİYOR':O.hcLbl(s);
window.kontrolRealNodeCard=function(n,d){ const h=O.kontrolRealNodeCard(n,d); const ph=NODE_PH[n.id];
  return (ph&&h.indexOf('BEKLİYOR')>=0)?h.replace('BEKLİYOR','BEKLİYOR · '+esc(ph[1])):h; };

/* ---------------- Risk ekranı: gerçek ayarlar ---------------- */
window.NM_RISK=null;
async function loadRiskReal(){
  const [panel,lim,g,tr,md,h]=await Promise.all([getRiskPanelReal(),fetchJSON('/api/risk/limits'),fetchJSON('/api/risk/entry-guards'),
    fetchJSON('/api/trailing'),fetchJSON('/api/modes'),fetchJSON('/api/health')]);
  NM_RISK={panel,lim,g,tr,md,h};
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
  const pendRows=(typeof RISK_SECTIONS!=='undefined'?RISK_SECTIONS:[]).map(s=>s.title+': '+s.rows.map(r=>r[0]).join(', ')).join(' · ');
  h+=pendingPanel('Genişletilmiş risk politikası (haftalık/aylık limit, VaR/ES, korelasyon, Kelly, spread/kayma filtreleri…)','RISK',
    'Prototipteki bu alanların N-Memobot risk motorunda karşılığı yok; RISK fazında eklenecek ya da kullanıcı onayıyla KALDIRILACAK. Örnek giriş kutuları gösterilmez.',
    '<details style="margin-top:8px"><summary class="mut" style="font-size:11.5px;cursor:pointer">Alan listesi</summary><p class="mut" style="font-size:11px">'+esc(pendRows)+'</p></details>');
  return h;
}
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
window.nmSaveModes=()=>saveTo('/api/modes',{modes:{operator_confirm:v('nmM_operator_confirm'),external_policy:v('nmM_external_policy')}},'nmMMsg','Çalışma modları');

/* ---------------- Ana Sayfa: ajan şeridi gerçek ---------------- */
window.renderAgents=async function(){
  const row=document.getElementById('agentRow'); if(!row) return;
  const [h,risk,st,co]=await Promise.all([fetchJSON('/api/health'),getRiskPanelReal(),fetchJSON('/api/strategies'),fetchJSON('/api/coordinator')]);
  const c=n=>h&&h.checks?h.checks.find(x=>x.name===n):null;
  const col=s=>({OK:'var(--good)',WARN:'var(--warn)',FAIL:'var(--bad)'}[s]||'var(--mut)');
  const ag=[['Veri',(c('WebSocket bağlantıları')||{}).state,(c('WebSocket bağlantıları')||{}).detail],
    ['Haber','PENDING','BEKLİYOR · N4-09'],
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
  topbar(); setInterval(topbar,15000);
  renderAgents();
}
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot); else boot();
})();
