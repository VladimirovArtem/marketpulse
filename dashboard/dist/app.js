'use strict';
const D=window.MARKETPULSE,A=D.analysis,E=D.experiments,M=D.model,Q=D.data_quality;
const N=x=>new Intl.NumberFormat('ru-RU',{maximumFractionDigits:0}).format(x);
const F=(x,d=2)=>new Intl.NumberFormat('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d}).format(x);
const P=(x,d=2)=>F(x*100,d)+'%';
const esc=x=>String(x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const app=document.getElementById('app');
let active='overview',availabilityMode='raw';
const kpi = (label, value, note) => `<div class="kpi"><span class="kpi-label">${label}</span><strong class="kpi-value">${value}</strong><span class="kpi-note">${note}</span></div>`;
function intro(number, kind, title, description, metric, value, note) {
  return `<section class="intro">
    <div class="chapter-copy"><p class="folio"><span>${number} / 04</span> ${kind}</p>
      <h1>${title}</h1><p class="lead">${description}</p>
    </div>
    <div class="primary-stat"><span>${metric}</span><strong>${value}</strong><small>${note}</small></div>
  </section>`;
}
function insight(title, text, href, action) {
  return `<aside class="insight"><div><strong>${title}</strong><p>${text}</p></div>
    ${href ? `<a class="action" href="${href}">${action} <span aria-hidden="true">→</span></a>` : ''}</aside>`;
}

// Render at the actual panel width so axis labels stay legible in narrow layouts.
const chartData = new WeakMap();
const chartObserver = new ResizeObserver(entries => {
  for (const entry of entries) drawChart(entry.target);
});
function setChart(id, values, options) {
  const panel = document.getElementById(id);
  chartData.set(panel, {values, ...options});
  chartObserver.observe(panel);
  drawChart(panel);
}
function drawChart(panel) {
  const {values, labels, positions, title, percent = false, target, selectedIndex, onSelect, color = 'var(--green)'} = chartData.get(panel);
  const width = panel.clientWidth;
  if (!width || !values.length) return;
  const height = width < 400 ? 188 : 224;
  const left = percent ? 54 : 52, right = 8, top = 24, bottom = height - 28;
  const maximum = Math.max(...values, target || 0);
  const roughStep = (maximum || 1) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(roughStep));
  const step = [1, 2, 2.5, 5, 10].find(n => n * magnitude >= roughStep) * magnitude;
  const ceiling = Math.ceil((maximum || step) / step) * step;
  const first = positions?.[0] ?? 0;
  const last = positions?.[positions.length - 1] ?? values.length - 1;
  const x = i => left + ((positions?.[i] ?? i) - first) / (last - first || 1) * (width - left - right);
  const y = v => bottom - v / ceiling * (bottom - top);
  const format = v => percent ? P(v, ceiling < .1 ? 2 : 0) : N(v);
  const parts = [`<svg class="chart" role="img" aria-label="${esc(title)}" viewBox="0 0 ${width} ${height}"><title>${esc(title)}</title>`];
  for (let i = 0; i <= Math.round(ceiling / step); i++) {
    const v = i * step;
    parts.push(`<line class="gridline" x1="${left}" x2="${width-right}" y1="${y(v)}" y2="${y(v)}"/>
      <text x="${left-8}" y="${y(v)+4}" text-anchor="end">${format(v)}</text>`);
  }
  const path = values.map((v,i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(v).toFixed(1)).join(' ');
  parts.push(`<path d="${path} L${x(values.length-1)},${bottom} L${x(0)},${bottom}Z" fill="${color}" opacity=".06"/>`);
  if (target !== undefined) parts.push(`<line x1="${left}" x2="${width-right}" y1="${y(target)}" y2="${y(target)}" stroke="var(--muted)" stroke-dasharray="4 4"/>`);
  parts.push(`<path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/>`);
  for (const i of new Set([0, Math.floor((values.length - 1) / 2), values.length - 1])) {
    const anchor = i === 0 ? 'start' : i === values.length-1 ? 'end' : 'middle';
    parts.push(`<text x="${x(i)}" y="${height-6}" text-anchor="${anchor}">${esc(labels[i])}</text>`);
  }
  if (selectedIndex !== undefined) {
    const i = selectedIndex;
    const value = values[i];
    const toLeft = x(i) > (width + left)/2;
    parts.push(`<line x1="${x(i)}" x2="${x(i)}" y1="${top}" y2="${bottom}" stroke="var(--muted)" stroke-dasharray="2 4" opacity=".6"/>
      <circle cx="${x(i)}" cy="${y(value)}" r="4" fill="${color}" stroke="white" stroke-width="1.5"/>
      <text class="chart-annotation" x="${x(i)+(toLeft ? -6 : 6)}" y="${y(value)-10}" text-anchor="${toLeft ? 'end' : 'start'}">${esc(labels[i])} · ${format(value)}</text>`);
  }
  if (onSelect) {
    panel.onclick = event => {
      const index = Math.round((event.clientX - panel.getBoundingClientRect().left - left) / (width - left - right) * (values.length - 1));
      if (index >= 0 && index < values.length) onSelect(index);
    };
  }
  panel.innerHTML = parts.join('') + '</svg>';
}
function bar(label,rate,count,ci,color='',max=.02){return `<div class="stat-bar ${color}"><div class="stat-bar-label"><span>${label}</span><strong>${P(rate)}</strong></div><div class="track"><i style="width:${100*Math.min(1,rate/max)}%"></i></div><small>${count?N(count)+' посетителей · ':''}${ci?'95% CI '+P(ci[0])+'–'+P(ci[1]):'Единые веса категорий и недель'}</small></div>`;}
function overview(){
 const o=A.overview;
 app.innerHTML=intro('01', 'Журнал событий', 'От просмотра до покупки', 'Журнал событий Retailrocket за май — сентябрь 2015 года. Проследим путь одного товара от карточки до заказа в пределах одной сессии.', 'Сессии с покупкой', P(o.any_purchase_sessions/o.complete_sessions), `${N(o.any_purchase_sessions)} из ${N(o.complete_sessions)} полных сессий`)+
 `<div class="kpis">${kpi('Событий после очистки',F(Q.clean_events/1e6,2)+' млн',N(Q.duplicates_removed)+' удалённых дублей')}${kpi('Наблюдаемых посетителей',F(Q.visitors/1e6,2)+' млн','Уникальные идентификаторы')}${kpi('Известна доступность',P(1-Q.availability_unknown/Q.clean_events,1),'На момент события')}</div>`+
 `<div class="grid"><section class="card"><div class="card-head"><h2>Динамика по дням</h2><span class="tag">Retailrocket · UTC</span></div><div class="controls trend-controls"><label class="sr-only" for="metric">Показатель</label><select id="metric"><option value="sessions">Количество сессий</option><option value="conversion">Конверсия в покупку</option></select><label class="sr-only" for="month">Период</label><select id="month"><option value="all">Весь период</option><option value="05">Май</option><option value="06">Июнь</option><option value="07">Июль</option><option value="08">Август</option><option value="09">Сентябрь</option></select></div><div id="trend"></div><div class="day-readout"><label for="trend-day">День на графике</label>
   <select id="trend-day"></select><output id="day-result" for="trend-day" aria-live="polite"></output></div><div class="chart-caption"><span id="trend-total"></span><span id="trend-coverage"></span></div></section><section class="card"><div class="card-head"><h2>Строгая воронка</h2><span class="tag">Весь период</span></div><p class="sub">Последовательные действия с одним товаром в одной сессии</p>
   <div class="segment" role="group" aria-label="Знаменатель воронки"><button type="button" id="from-start" aria-pressed="true">От просмотров</button><button type="button" id="from-previous" aria-pressed="false">От шага</button></div>
   <div id="funnel"></div><p class="small">Ещё ${N(o.purchases_outside_funnel)} покупающих сессий не имеют полной наблюдаемой цепочки.</p></section></div>`+
 insight('Следующая гипотеза — доступные альтернативы','Начало пути с недоступного товара связано с меньшей вероятностью покупки. Сначала проверяем состав аудитории, затем планируем эксперимент.', '#availability', 'Сравнить группы')+
 `<div class="grid equal"><section class="card"><h2>Первый вход и возвращения</h2><p class="sub">Сессии, начавшиеся с просмотра. Интервалы учитывают повторные визиты одного человека.</p>${A.segments.map(s=>bar(s.returning_observed?'Возвращающиеся':'Первая наблюдаемая сессия',s.conversion,null,s.ci,'',.02)).join('')}<p class="small">Первая активность в логе не означает первого визита за всё время.</p></section><section class="card"><h2>Что делает анализ проверяемым</h2><ul class="method-list"><li>Свойства товаров присоединены на момент события.</li><li>Последние неполные сессии исключены.</li><li>7-дневные метрики рассчитаны на дозревших когортах.</li><li>ML использует только прошлую историю.</li><li>Наблюдаемые различия отделены от причинных эффектов.</li></ul><a class="link" href="research.md" download>Скачать полный отчёт ↓</a></section></div>`;
 document.getElementById('metric').onchange = drawTrend;
 document.getElementById('month').onchange = drawTrend;
 document.getElementById('from-start').onclick = () => drawFunnel(false);
 document.getElementById('from-previous').onclick = () => drawFunnel(true);
 drawFunnel(false);
 drawTrend();
}
function drawFunnel(previousStep) {
  const o = A.overview;
  const steps = [
    ['Просмотр', o.viewed_sessions, 'сессий с просмотром'],
    ['Добавление в корзину', o.cart_sessions, 'сессий с корзиной'],
    ['Покупка', o.ordered_purchase_sessions, 'покупающих сессий']
  ];
  const rows = steps.map(([label, count], i) => {
    const denominator = previousStep && i > 0 ? i-1 : 0;
    const rate = count / steps[denominator][1];
    return `<div class="funnel-step"><div class="funnel-line"><span><small>${i+1}.</small> ${label}</span><b>${N(count)}</b></div>
      <div class="track"><i style="width:${100*rate}%"></i></div>
      <div class="funnel-meta"><span>От ${steps[denominator][2]}</span><strong>${P(rate)}</strong></div></div>`;
  });
  document.getElementById('funnel').innerHTML = rows.join('');
  document.getElementById('from-start').setAttribute('aria-pressed', String(!previousStep));
  document.getElementById('from-previous').setAttribute('aria-pressed', String(previousStep));
}
function drawTrend() {
  const month = document.getElementById('month').value;
  const conversion = document.getElementById('metric').value === 'conversion';
  const rows = A.daily.filter(r => month === 'all' || r.day.slice(5,7) === month);
  const sessions = rows.reduce((n,r) => n + r.sessions, 0);
  const buyers = rows.reduce((n,r) => n + r.purchase_sessions, 0);
  const days = document.getElementById('trend-day');
  const prior = days.value;
  const labels = rows.map(r => r.day.slice(8,10) + '.' + r.day.slice(5,7));
  const values = rows.map(r => conversion ? r.purchase_sessions / r.sessions : r.sessions);
  days.innerHTML = rows.map((r,i) => `<option value="${r.day}">${labels[i]}.${r.day.slice(0,4)}</option>`).join('');
  const previousIndex = rows.findIndex(r => r.day === prior);
  days.selectedIndex = previousIndex >= 0 ? previousIndex : values.indexOf(Math.max(...values));
  function inspectDay() {
    const i = days.selectedIndex;
    const r = rows[i];
    document.getElementById('day-result').textContent = `${N(r.sessions)} сессий · ${N(r.purchase_sessions)} с покупкой (${P(r.purchase_sessions/r.sessions)})`;
    setChart('trend', values, {percent: conversion, selectedIndex: i, labels,
      onSelect(index) {
        days.selectedIndex = index;
        inspectDay();
      },
      title: conversion ? 'Доля сессий с покупкой по дням' : 'Количество сессий по дням'});
  }
  const firstDay = rows[0].day;
  const lastDay = rows[rows.length - 1].day;
  const boundary = firstDay === A.daily[0].day || lastDay === A.daily[A.daily.length - 1].day;
  document.getElementById('trend-coverage').textContent = boundary ? 'Границы исходного журнала могут быть неполными' : 'Полный календарный месяц';
  days.onchange = inspectDay;
  inspectDay();
  document.getElementById('trend-total').textContent = N(sessions) + ' сессий · ' + P(buyers/sessions) + ' с покупкой';
}
function availability(){let un=A.availability.find(x=>x.available===0),av=A.availability.find(x=>x.available===1),s=A.standardized;
 app.innerHTML=intro('02', 'Наблюдаемые группы', 'Доступность при первом просмотре', 'Сравниваем долю посетителей, купивших любой товар в течение семи дней после первого наблюдаемого входа. В расчёт входят только полные окна наблюдения.', 'Покупка после входа через недоступный товар', P(un.conversion,3), `${N(un.buyers)} из ${N(un.visitors)} посетителей за 7 дней`)+
 `<div class="kpis">${kpi('Вход через недоступный товар',N(un.visitors),P(un.visitors/A.baseline.visitors,1)+' целевой когорты')}${kpi('Вход через доступный товар',P(av.conversion,3),'Покупка за 7 дней')}${kpi('Неизвестный статус',P(A.sensitivity.unknown/A.sensitivity.eligible,1),'Доля всех подходящих посетителей')}</div>`+
 `<div class="grid"><section class="card"><div class="card-head"><h2>Статус на первом просмотре</h2><div class="segment"><button id="raw-mode" aria-pressed="${availabilityMode==='raw'}" class="${availabilityMode==='raw'?'selected':''}">Исходные группы</button><button id="std-mode" aria-pressed="${availabilityMode==='standardized'}" class="${availabilityMode==='standardized'?'selected':''}">Стандартизация</button></div></div><p class="sub" id="availability-note"></p><div id="availability-bars"></div><div class="warning">Связь не доказывает причину. Намерение пользователя, цена и источник трафика не наблюдаются.</div></section><section class="card"><p class="eyebrow">После стандартизации</p><h2>Разница сохраняется</h2><div class="result-number">${F(100*s.difference,2)} <span>п.п.</span></div><p class="small">95% bootstrap CI: ${F(100*s.ci[0],3)}–${F(100*s.ci[1],3)} п.п.<br>Доступные минус недоступные товары.</p><div class="rule"></div><div class="mini-grid"><div><h3>${N(s.strata)}</h3><span class="small">общих страт</span></div><div><h3>${P(s.share_of_known_visitors,1)}</h3><span class="small">покрытие известных</span></div><div><h3>≥30</h3><span class="small">на статус в страте</span></div></div><p class="small space">Веса рассчитаны по категории и неделе. Оценка относится к сопоставимой части групп. Причинный эффект требует эксперимента.</p></section></div>`+
 insight('Какие альтернативы предложить покупателю','Показать доступные альтернативы на карточке недоступного товара. Перед тестом оценить свежий трафик, минимально полезный эффект и экономику разработки.', '#experiments', 'Рассчитать A/B-тест')+
 `<section class="card"><div class="card-head"><h2>Возвращаемость когорт</h2><span class="tag">По неделе первого события</span></div><p class="sub">Календарные UTC-недели · W0 = неделя первого события · — = окно ещё не завершилось</p><div class="table-scroll retention" role="region" tabindex="0" aria-label="Таблица возвращаемости по когортам">${retentionTable()}</div><p class="small">Показаны первые 10 когорт. Первая неделя данных частичная; это не когорты регистрации.</p></section>`;
 document.getElementById('raw-mode').onclick=()=>{availabilityMode='raw';availability();document.getElementById('raw-mode').focus();};document.getElementById('std-mode').onclick=()=>{availabilityMode='standardized';availability();document.getElementById('std-mode').focus();};
 document.getElementById('availability-note').textContent=availabilityMode==='raw'?'Исходная конверсия и 95% интервалы Wilson':'Единые веса для категорий и недель, представленных в обеих группах';
 document.getElementById('availability-bars').innerHTML=availabilityMode==='raw'?A.availability.map(r=>bar(r.available===1?'Доступен':r.available===0?'Недоступен':'Статус неизвестен',r.conversion,r.visitors,r.ci,r.available===0?'orange':r.available===null?'gray':'')).join(''):bar('Недоступен',s.unavailable_rate,null,null,'orange')+bar('Доступен',s.available_rate,null,null)+`<p class="small">${N(s.covered_visitors)} посетителей в сравнимых категориях и неделях. CI рассчитан для разницы, а не отдельных стандартизованных долей.</p>`;
}
function retentionTable(){const cohorts=[...new Set(A.retention.map(x=>x.cohort))].slice(0,10);return '<table><thead><tr><th>Когорта</th><th>Размер</th>'+[0,1,2,3,4].map(x=>'<th>W'+x+'</th>').join('')+'</tr></thead><tbody>'+cohorts.map(c=>{let rows=A.retention.filter(x=>x.cohort===c);return `<tr><td>${c}</td><td>${N(rows[0].cohort_size)}</td>`+rows.map(r=>`<td style="background:${r.retained===null?'#f5f6f2':r.week===0?'#edf2e4':`rgba(70,112,57,${.06+Math.min(.65,(r.retained/r.cohort_size)*10)})`}">${r.retained===null?'—':P(r.retained/r.cohort_size,1)}</td>`).join('')+'</tr>';}).join('')+'</tbody></table>';}
function experiments(){const aa=E.aa,pe=E.peeking;
 app.innerHTML=intro('03', 'Симуляции', 'Ошибки и мощность A/B-теста', `По ${N(E.repetitions)} запусков каждого сценария. Как часто тест находит случайный эффект и сколько посетителей потребуется для проверки альтернативных товаров?`, 'Ложные срабатывания при наивном тесте', P(aa.naive_sessions.rate,1), `${N(aa.naive_sessions.significant)} из ${N(E.repetitions)} запусков A/A`)+
 `<div class="kpis">${kpi('С учётом посетителей',P(aa.user_clustered.rate,1),'Ложные срабатывания в A/A')}${kpi('Один финальный анализ',P(pe.final_only.rate,1),'Биномиальная симуляция H₀')}${kpi('10 просмотров результата',P(pe.any_of_ten.rate,1),'Хотя бы один p < 0,05')}</div>`+
 `<div class="grid equal"><section class="card"><h2>Как повторные сессии искажают тест</h2><p class="sub">A/A · независимые bootstrap-копии visitor-кластеров</p>${bar('Наивный тест сессий',aa.naive_sessions.rate,null,aa.naive_sessions.ci,'orange',.35)}${bar('Delta method по посетителям',aa.user_clustered.rate,null,aa.user_clustered.ci,'',.35)}<p class="small">По ${N(aa.users_per_group)} пользователей на группу. Номинальный уровень — 5%. CI учитывает неопределённость симуляций; реального назначения в A/B здесь нет.</p></section><section class="card"><h2>Цена постоянного подсматривания</h2><p class="sub">Доля траекторий хотя бы с одним p &lt; 0,05</p><div id="peeking-plot"></div><div class="chart-caption"><span>Оранжевая линия — накопленная ошибка</span><span>Пунктир — 5%</span></div><p class="small">10 равномерных просмотров одних и тех же траекторий. Обычный fixed-horizon тест не рассчитан на такую остановку.</p></section></div>`+
 `<div class="grid"><section class="card"><div class="card-head"><h2>Планировщик теста альтернатив</h2><span class="tag">Сценарный расчёт</span></div><p class="sub">Участвуют посетители, для которых при первом входе на недоступную карточку нашлись три замены в той же категории. Наличие каждой подтверждено за последние семь суток. Основная метрика — покупка за 7 дней.</p><div class="slider-block"><label class="range-label" for="lift"><span>Минимальный относительный эффект</span><b id="lift-label">+10%</b></label><input id="lift" type="range" min="5" max="50" step="5" value="10"></div><div class="controls"><label for="power">Мощность</label><select id="power"><option value="0.8">80%</option><option value="0.9">90%</option></select><label for="traffic">Участников в день</label><input id="traffic" aria-describedby="feasibility" type="number" required step="1" min="1" max="10000000" value="${Math.round(E.plan.daily_eligible_visitors)}"></div><p class="small">Историческая база ${P(E.plan.baseline,3)} · двусторонний α = 0,05 · 50/50</p><div class="calc-result" aria-live="polite"><div><b id="sample-size"></b><span>посетителей на вариант</span></div><div><b id="duration"></b><span>дней набора + 7 дозревания</span></div></div><div class="warning" id="feasibility"></div></section><section class="card"><h2>Проверка расчётной мощности</h2><p class="sub">Зафиксированный сценарий +10%, power 80%; не меняется вместе с калькулятором.</p><div id="power-plot"></div><p class="small">При расчётной выборке: ${P(E.power.find(x=>x.fraction===1).rate,1)} обнаружений эффекта. Симуляция использует заданный эффект; она не подтверждает эффективность функции.</p></section></div>`+
 insight('Когда окупится блок замен','В записке для команды сопоставлены требуемый прирост покупок, стоимость разработки и срок теста. Расчёт использует исторический поток Retailrocket.', 'decision.md', 'Открыть решение');
 setChart('peeking-plot', pe.curve.map(x => x.rate), {percent: true, labels: pe.curve.map(x => '№' + x.look), target: .05, color: '#98633e', title: 'Ложные срабатывания по числу просмотров'});
 setChart('power-plot', E.power.map(x => x.rate), {percent: true, positions: E.power.map(x => x.fraction), labels: E.power.map(x => F(x.fraction,2) + '× N'), target: .8, title: 'Мощность при разных размерах выборки'});
 ['lift','power','traffic'].forEach(id=>document.getElementById(id).oninput=calculate);calculate();
}
function plannedSample(p,lift,power=.8){const p1=p*(1+lift),avg=(p+p1)/2,z=power===.9?1.2815515655:.8416212336;return Math.ceil(((1.9599639845*Math.sqrt(2*avg*(1-avg))+z*Math.sqrt(p*(1-p)+p1*(1-p1)))/(p1-p))**2);}
function calculate(){const lift=+document.getElementById('lift').value/100,power=+document.getElementById('power').value,traffic=+document.getElementById('traffic').value,n=plannedSample(E.plan.baseline,lift,power);document.getElementById('lift-label').textContent='+'+P(lift,0);document.getElementById('sample-size').textContent=N(n);const invalidTraffic=!document.getElementById('traffic').validity.valid;document.getElementById('traffic').setAttribute('aria-invalid',String(invalidTraffic));if(invalidTraffic){document.getElementById('duration').textContent='—';document.getElementById('feasibility').textContent='Введите целое число участников в день от 1 до 10 000 000.';return;}const days=Math.ceil(2*n/traffic);document.getElementById('duration').textContent=N(days);document.getElementById('feasibility').textContent=(days>60?'На заданном трафике набор слишком долгий для короткого эксперимента. ':'Оценка предполагает постоянный поток и стабильную базовую конверсию. ')+`Абсолютный эффект: ${F(E.plan.baseline*lift*100,3)} п.п. После набора нужны ещё 7 суток наблюдения.`;}
function model(){const selected=M.models.find(x=>x.model===M.selected),c=M.calibration;
 app.innerHTML=intro('04', 'Проверка на будущем периоде', 'Прогноз покупки в сессии', 'Модель оценивает вероятность покупки при входе. Признаки берём из прошлого, а качество проверяем на более поздних сессиях.', 'Average Precision', F(selected.test.average_precision,3), 'Для постоянного прогноза '+F(M.baseline.average_precision,4))+
 `<div class="kpis">${kpi('ROC-AUC',F(selected.test.roc_auc,3),'На отложенном будущем периоде')}${kpi('Lift верхнего дециля',F(selected.test.top_decile_lift,2)+'×','Концентрация покупок, не uplift')}${kpi('Тестовые сессии',N(M.split.test),'С 21 августа 2015')}</div>`+
 `<section class="card"><div class="card-head"><h2>Качество на тестовой выборке</h2><span class="tag">Выбор по AP на валидации</span></div><div class="table-scroll" role="region" tabindex="0" aria-label="Сравнение моделей"><table><thead><tr><th>Модель</th><th class="num">AP</th><th class="num">ROC-AUC</th><th class="num">Brier ↓</th><th class="num">Log loss ↓</th></tr></thead><tbody>${[{model:'Константная частота',test:M.baseline},...M.models].map(r=>`<tr class="${r.model===M.selected?'model-choice':''}"><td>${esc(({logistic:'Логистическая регрессия',gradient_boosting:'Градиентный бустинг'})[r.model] || r.model)} ${r.model===M.selected?'<span class="selected-model">Выбрана</span>':''}</td><td class="num">${F(r.test.average_precision,4)}</td><td class="num">${F(r.test.roc_auc,4)}</td><td class="num">${F(r.test.brier,5)}</td><td class="num">${F(r.test.log_loss,5)}</td></tr>`).join('')}</tbody></table></div><p class="small">У логистической регрессии Brier и log loss хуже константного baseline: ранжирование и качество вероятностей — разные свойства.</p></section>`+
 `<div class="grid equal space"><section class="card"><h2>Временная валидация</h2><ul class="method-list"><li>Train: до 24 июля; случайные ${N(M.split.train_used)} из ${N(M.split.train_available)} сессий.</li><li>Validation: 24 июля — 20 августа (${N(M.split.validation)}).</li><li>Test: с 21 августа (${N(M.split.test)}).</li><li>${M.split.purged} сессий, пересекающих границы, исключены.</li><li>Преобразования признаков обучаются только на train.</li><li>ID возвращающихся посетителей могут повторяться между периодами.</li></ul></section><section class="card"><h2>Проверка вероятностей</h2><p class="sub">Фиксированные интервалы прогнозов; дополнительная калибровка не проводилась.</p><div class="table-scroll" role="region" tabindex="0" aria-label="Калибровка вероятностей"><table><thead><tr><th>Интервал</th><th class="num">N</th><th class="num">Прогноз</th><th class="num">Факт</th></tr></thead><tbody>${c.map(r=>`<tr><td>${P(r.lower,1)}–${P(r.upper,1)}</td><td class="num">${N(r.n)}</td><td class="num">${P(r.predicted)}</td><td class="num">${P(r.observed)}</td></tr>`).join('')}</tbody></table></div></section></div>`+
 insight('Высокая вероятность покупки не означает высокий эффект воздействия','Модель прогнозирует наблюдаемую покупку. Для выбора пользователей по дополнительному эффекту нужны данные о воздействии и отдельный причинный дизайн.')+
 `<section class="card"><h2>Проверки и воспроизводимость</h2><div class="mini-grid space"><div class="mini"><b>16</b><span>Тестов SQL, временных границ и статистики</span></div><div class="mini"><b>0</b><span>Присоединений свойств из будущего</span></div><div class="mini"><b>SHA-256</b><span>Зафиксирован для каждого исходного CSV</span></div></div><p class="small space">Полные определения, ограничения и результаты доступны в отчёте. Данные эксперимента и causal uplift в проекте отсутствуют.</p><a class="link" href="research.md" download>Скачать исследование ↓</a></section>`;
}
const pages = {overview, availability, experiments, model};
const masthead = document.querySelector('.masthead');
const exportsMenu = document.querySelector('.exports');
const menuToggle = document.querySelector('.menu-toggle');
function setMenu(open) {
  masthead.toggleAttribute('data-open', open);
  menuToggle.setAttribute('aria-expanded', String(open));
}
menuToggle.addEventListener('click', () => {
  exportsMenu.open = false;
  setMenu(!masthead.hasAttribute('data-open'));
});
exportsMenu.addEventListener('toggle', () => { if (exportsMenu.open) setMenu(false); });
document.addEventListener('click', event => {
  if (!exportsMenu.contains(event.target)) exportsMenu.open = false;
  if (!masthead.contains(event.target)) setMenu(false);
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  if (exportsMenu.open) {
    exportsMenu.open = false;
    exportsMenu.querySelector('summary').focus();
  } else if (masthead.hasAttribute('data-open')) {
    setMenu(false);
    menuToggle.focus();
  }
});
function render(page) {
  chartObserver.disconnect();
  active = Object.hasOwn(pages, page) ? page : 'overview';
  for (const link of document.querySelectorAll('.nav')) {
    const current = link.dataset.page === active;
    link.classList.toggle('active', current);
    if (current) {
      link.setAttribute('aria-current', 'page');
      document.title = 'MarketPulse · ' + link.lastChild.textContent;
    } else link.removeAttribute('aria-current');
  }
  exportsMenu.open = false;
  pages[active]();
  setMenu(false);
}
document.querySelector('.skip').addEventListener('click', event => {
  event.preventDefault();
  app.focus();
});
document.querySelectorAll('.nav, .brand').forEach(link => link.addEventListener('click', () => {
  if (link.hash === location.hash) {
    setMenu(false);
    app.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
}));
window.addEventListener('hashchange', () => {
  render(location.hash.slice(1));
  app.focus({preventScroll: true});
  window.scrollTo(0, 0);
});
render(location.hash.slice(1));
