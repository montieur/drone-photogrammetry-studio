'use strict';

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)) ? '—' : Number(v).toLocaleString('pt-BR', { minimumFractionDigits: d, maximumFractionDigits: d });
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const app = {
  projeto: null, dados: null, passo: 1,
  pontoSel: null, cand: [], candSel: null,
  visor: { cx: 0, cy: 0, tam: 1200, mark: null },
  mapas: {}, timerProc: null, timerImport: null,
};

// ------------------------------------------------------------------ util

function toast(msg, erro = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast mostrar' + (erro ? ' erro' : '');
  clearTimeout(t._t);
  t._t = setTimeout(() => (t.className = 'toast'), erro ? 6000 : 2500);
}

async function api(caminho, corpo) {
  const op = corpo === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) };
  const r = await fetch('/api/' + caminho, op);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.erro || ('Erro ' + r.status));
  return j;
}

const prj = (acao = '', q = '') => `projeto/${encodeURIComponent(app.projeto)}${acao ? '/' + acao : ''}${q ? '?' + q : ''}`;

function mapa(id) {
  if (app.mapas[id]) { setTimeout(() => app.mapas[id].invalidateSize(), 50); return app.mapas[id]; }
  // zoom até 24: além do nível nativo do mapa de fundo a imagem é ampliada (o ortomosaico tem tiles próprios em resolução total)
  const m = L.map(id, { zoomControl: true, maxZoom: 24, zoomSnap: 0.5, zoomDelta: 0.5, wheelPxPerZoomLevel: 90 });
  // No interior do Brasil (medido em campo) a Esri costuma ter imagem até o nível 18; acima disso devolve o quadro
  // "Map data not yet available" em vez de erro. Pedir no máximo o 18 e ampliar a partir dele.
  const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 24, maxNativeZoom: 18, attribution: 'Esri World Imagery' });
  const osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 24, maxNativeZoom: 19, attribution: '© OpenStreetMap' });
  L.control.scale({ imperial: false }).addTo(m);
  sat.addTo(m);
  L.control.layers({ 'Satélite': sat, 'Mapa': osm }).addTo(m);
  m.camadas = L.layerGroup().addTo(m);
  m.setView([-15, -50], 4);
  app.mapas[id] = m;
  return m;
}

// ------------------------------------------------------------------ navegação

function irPara(n) {
  if (n > 1 && !app.projeto) { toast('Escolha ou crie um projeto primeiro.', true); n = 1; }
  app.passo = n;
  $$('.painel').forEach((p) => p.classList.toggle('ativo', p.id === 'p' + n));
  $$('#passos button').forEach((b) => b.classList.toggle('ativo', +b.dataset.passo === n));
  try { localStorage.setItem('studio_passo', n); } catch (e) { /* sem armazenamento */ }
  ({ 1: mostrarProjetos, 2: mostrarFotos, 3: mostrarGcp, 4: mostrarParametros, 5: mostrarProcessamento, 6: mostrarResultados })[n]();
}

function marcarPassos() {
  const d = app.dados;
  const feito = {
    1: !!app.projeto,
    2: d && d.fotos.analisado,
    3: d && d.gcp.prontos >= 3,
    4: d && d.processado, 5: d && d.processado, 6: false,
  };
  $$('#passos button').forEach((b) => {
    const n = +b.dataset.passo;
    b.disabled = n > 1 && !app.projeto;
    b.classList.toggle('feito', !!feito[n] && n !== app.passo);
  });
  $('#projetoAtual').textContent = app.projeto ? 'Projeto: ' + app.projeto : '';
}

async function carregarProjeto() {
  if (!app.projeto) return;
  app.dados = await api(prj());
  marcarPassos();
}

// ------------------------------------------------------------------ 1. projeto

async function mostrarProjetos() {
  const lista = await api('projetos');
  const ult = { falhou: 'último falhou', cancelado: 'último cancelado', interrompido: 'último interrompido' };
  lista.filter((p) => p.mover_msg).forEach((p) => toast(`${p.nome}: ${p.mover_msg}`, true));
  $('#listaProjetos').innerHTML = lista.length ? lista.map((p) => p.indisponivel ? `
    <div class="card indisponivel" data-nome="${esc(p.nome)}" data-indisponivel="1">
      <strong>${esc(p.nome)}</strong>
      <small class="aviso">Pasta inacessível: ${esc(p.local || '')}</small>
      <div class="linha-info"><span class="etiqueta">unidade desconectada ou pasta movida por fora do programa</span></div>
      <div class="card-acoes">
        <button data-acao="localizar">Localizar…</button>
        <button data-acao="excluir">Remover da lista</button>
      </div>
    </div>` : `
    <div class="card ${p.nome === app.projeto ? 'sel' : ''}" data-nome="${esc(p.nome)}">
      <strong>${esc(p.nome)}</strong>
      <small>${p.fotos} fotos · ${fmt(p.gb, 1)} GB · ${new Date(p.modificado * 1000).toLocaleDateString('pt-BR')}</small>
      ${p.local ? `<small class="local" title="Projeto guardado fora da pasta padrão">📍 ${esc(p.local)}</small>` : ''}
      ${p.movendo ? `<div class="movendo"><small>Movendo para ${esc(p.movendo.destino)} — ${esc(p.movendo.fase)} ${fmt(p.movendo.copiado / 2 ** 30, 1)} de ${fmt(p.movendo.total / 2 ** 30, 1)} GB</small>
        <div class="barra"><i style="width:${Math.round(100 * p.movendo.copiado / Math.max(1, p.movendo.total))}%"></i></div></div>` : ''}
      <div class="linha-info">
        ${p.rodando ? '<span class="etiqueta rod">processando</span>' : p.processado ? '<span class="etiqueta ok">processado</span>' : '<span class="etiqueta">não processado</span>'}
        ${!p.rodando && ult[p.ultimo] ? `<span class="etiqueta rod">${ult[p.ultimo]}</span>` : ''}
        ${p.roi ? '<span class="etiqueta">com área de interesse</span>' : ''}
        ${p.pontos ? `<span class="etiqueta">${p.pontos} pontos</span>` : ''}
      </div>
      <div class="card-acoes">
        <button data-acao="pasta">Abrir pasta</button>
        <button data-acao="renomear">Renomear</button>
        <button data-acao="duplicar">Duplicar</button>
        <button data-acao="mover" ${p.movendo || p.rodando ? 'disabled' : ''}>Mover…</button>
        <button data-acao="fotos">Adicionar fotos</button>
        <button data-acao="limpar" ${p.processado ? '' : 'disabled'}>Limpar resultados</button>
        <button data-acao="excluir" class="perigo">Excluir</button>
      </div>
    </div>`).join('') : '<p class="vazio">Nenhum projeto ainda. Crie o primeiro abaixo.</p>';
  mostrarFicha();
  $$('#listaProjetos .card').forEach((c) => {
    c.onclick = () => { if (!c.dataset.indisponivel) escolherProjeto(c.dataset.nome); };
    c.querySelectorAll('[data-acao]').forEach((b) => b.onclick = (ev) => { ev.stopPropagation(); acaoProjeto(c.dataset.nome, b.dataset.acao); });
  });
  marcarPassos();
  clearTimeout(app.timerMover);
  if (lista.some((p) => p.movendo)) app.timerMover = setTimeout(() => { if (app.passo === 1) mostrarProjetos(); }, 2000);
}

// ficha da máquina (passo 1): abre sozinha quando há algo que impede ou limita os processamentos
async function mostrarFicha() {
  try {
    const f = await api('maquina');
    const icone = { ok: '✓', aviso: '!', erro: '✕', info: 'i' };
    $('#fichaItens').innerHTML = f.itens.map((i) => `<div class="linha-ficha"><b class="${i.nivel}">${icone[i.nivel]}</b><span>${esc(i.titulo)}</span><span>${esc(i.texto)}</span></div>`).join('') +
      `<div class="dica" style="margin-top:6px">Pasta dos projetos: ${esc(f.pasta_projetos)}</div>`;
    const problemas = f.itens.filter((i) => i.nivel === 'erro' || i.nivel === 'aviso');
    $('#fichaResumo').textContent = problemas.length ? `— ${problemas.length} ponto(s) de atenção` : '— tudo certo para processar';
    if (f.itens.some((i) => i.nivel === 'erro')) $('#fichaMaquina').open = true;
  } catch (e) { /* ficha é só informativa */ }
}

async function acaoProjeto(nome, acao) {
  const rota = (a) => `projeto/${encodeURIComponent(nome)}/${a}`;
  try {
    if (acao === 'pasta') return void await api(rota('abrir'), { caminho: '' });
    if (acao === 'renomear') {
      const novo = prompt(`Novo nome para "${nome}" (letras, números, _ ou -):`, nome);
      if (!novo || novo === nome) return;
      await api(rota('renomear'), { novo: novo.trim() });
      if (app.projeto === nome) { app.projeto = novo.trim(); guardar('studio_projeto', app.projeto); }
      toast('Projeto renomeado.');
    }
    if (acao === 'duplicar') {
      const novo = prompt(`Nome da cópia de "${nome}".\nA cópia leva fotos, pontos, marcações e área de interesse, mas não os resultados. As fotos não ocupam espaço extra no mesmo disco.`, nome + '_copia');
      if (!novo) return;
      await api(rota('duplicar'), { novo: novo.trim() });
      toast('Cópia criada.');
    }
    if (acao === 'mover') {
      const d = await escolher('destino');
      if (!d.caminhos.length) return;
      const destino = d.caminhos[0];
      if (!confirm(`Mover o projeto "${nome}" para:\n${destino}\\${nome}\n\nNo mesmo disco é instantâneo. Em outro disco os arquivos são copiados, conferidos um a um e só então a pasta antiga é apagada.\nO programa continua encontrando o projeto no novo lugar.`)) return;
      const r = await api(rota('mover'), { destino });
      toast(r.movido ? `Projeto movido para ${r.destino}.` : `Movendo ${fmt(r.total_gb, 1)} GB em segundo plano…`);
    }
    if (acao === 'localizar') {
      const d = await escolher('projeto');
      if (!d.caminhos.length) return;
      const r = await api(rota('localizar'), { caminho: d.caminhos[0] });
      toast(`Projeto encontrado em ${r.local}.`);
    }
    if (acao === 'fotos') {
      const esc = await escolher('fotos');
      if (!esc.caminhos.length) return;
      const r = await api(rota('adicionar_fotos'), { arquivos: esc.caminhos });
      toast(`${r.adicionadas} fotos adicionadas. Confira o passo 2.`);
    }
    if (acao === 'limpar') {
      if (!confirm(`Apagar os resultados de "${nome}" (ortomosaico, MDS/MDT, nuvem, 3D, relatório)?\nFotos, pontos e marcações ficam. Os arquivos vão para a Lixeira.`)) return;
      const r = await api(rota('limpar'), {});
      toast(`${r.removidos} itens enviados para a Lixeira.`);
    }
    if (acao === 'excluir') {
      const card = document.querySelector(`#listaProjetos .card[data-nome="${CSS.escape(nome)}"]`);
      if (card && card.dataset.indisponivel ? !confirm(`Tirar "${nome}" da lista? Nenhum arquivo é apagado.`) : !confirm(`Excluir o projeto "${nome}" inteiro?\n\nA pasta vai para a Lixeira do Windows. Atenção: pastas muito grandes podem não caber na Lixeira e são apagadas de vez.\nFotos importadas do mesmo disco são só ligações: as originais continuam onde estavam.`)) return;
      const r = await api(rota('excluir'), {});
      if (app.projeto === nome) { app.projeto = null; app.dados = null; guardar('studio_projeto', ''); }
      toast(r.aviso || 'Projeto enviado para a Lixeira.', !!r.aviso);
    }
    mostrarProjetos();
  } catch (e) { toast(e.message, true); }
}

$('#btVincular').onclick = async () => {
  const d = await escolher('projeto');
  if (!d.caminhos.length) return;
  try {
    const r = await api('projetos/vincular', { caminho: d.caminhos[0] });
    toast(r.local ? `Projeto "${r.nome}" adicionado à lista (fica em ${r.local}).` : `Projeto "${r.nome}" já estava na pasta dos projetos.`);
    mostrarProjetos();
  } catch (e) { toast(e.message, true); }
};

function guardar(chave, valor) {
  try { localStorage.setItem(chave, valor); } catch (e) { /* sem armazenamento */ }
}

async function escolherProjeto(nome) {
  app.projeto = nome;
  app.pontoSel = null;
  try { localStorage.setItem('studio_projeto', nome); } catch (e) { /* sem armazenamento */ }
  await carregarProjeto();
  irPara(2);
}

// seletor nativo do Windows (o servidor abre a janela nesta máquina)
async function escolher(tipo, inicial) {
  toast('Abrindo a janela do Windows… (se não aparecer, procure-a na barra de tarefas)');
  try { return await api('escolher', { tipo, inicial: inicial || '' }); } catch (e) { toast(e.message, true); return { caminhos: [] }; }
}

function sugerirNome(caminho) {
  if ($('#novoNome').value.trim()) return;
  const partes = caminho.split(/[\\/]/).filter(Boolean);
  const base = (partes[partes.length - 1] || '').normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '');
  $('#novoNome').value = base.slice(0, 60);
}

app.novasFotos = null;
$('#novaOrigem').oninput = () => { app.novasFotos = null; $('#infoOrigem').textContent = ''; };
$('#btEscolherPasta').onclick = async () => {
  const r = await escolher('pasta', $('#novaOrigem').value.trim());
  if (!r.caminhos.length) return;
  app.novasFotos = null;
  $('#novaOrigem').value = r.caminhos[0];
  $('#infoOrigem').innerHTML = r.fotos >= 5 ? `${r.fotos} fotos encontradas nessa pasta.` : `<span class="aviso">Só ${r.fotos} fotos nessa pasta (mínimo 5).</span>`;
  sugerirNome(r.caminhos[0]);
};
$('#btEscolherFotos').onclick = async () => {
  const r = await escolher('fotos');
  if (!r.caminhos.length) return;
  app.novasFotos = r.caminhos;
  const pastaFotos = r.caminhos[0].replace(/[\\/][^\\/]+$/, '');
  $('#novaOrigem').value = `${r.caminhos.length} fotos escolhidas em ${pastaFotos}`;
  $('#infoOrigem').innerHTML = r.caminhos.length >= 5 ? `${r.caminhos.length} fotos escolhidas.` : `<span class="aviso">Só ${r.caminhos.length} fotos (mínimo 5).</span>`;
  sugerirNome(pastaFotos);
};

$('#btProcurarGcp').onclick = async () => {
  const atual = $('#arqGcp').value.trim().replace(/[\\/][^\\/]*$/, '');
  const r = await escolher('gcp', atual);
  if (r.caminhos.length) $('#arqGcp').value = r.caminhos[0];
};

// onde criar o projeto: pasta padrão ou outra (outro disco, unidade externa); a última escolha fica salva
async function mostrarLocal() {
  const c = $('#novoLocal').value.trim();
  try {
    const e = await api('espaco' + (c ? '?caminho=' + encodeURIComponent(c) : ''));
    if (!c) $('#novoLocal').value = e.caminho;
    $('#infoLocal').innerHTML = `${e.padrao ? 'Pasta padrão dos projetos' : 'Fora da pasta padrão: o programa guarda a referência e encontra o projeto normalmente'} · ` +
      `<span class="${e.livre_gb < 40 ? 'aviso' : ''}">${fmt(e.livre_gb, 0)} GB livres</span>` +
      (e.livre_gb < 40 ? ' — um voo de 400 fotos pode ocupar de 30 a 100 GB' : '') + (c.includes(' ') ? ' · <span class="erro">o caminho não pode ter espaços</span>' : '');
    guardar('studio_local_novo', e.padrao ? '' : e.caminho);
  } catch (err) { $('#infoLocal').innerHTML = `<span class="erro">${esc(err.message)}</span>`; }
}
$('#btEscolherLocal').onclick = async () => {
  const d = await escolher('destino', $('#novoLocal').value.trim());
  if (!d.caminhos.length) return;
  $('#novoLocal').value = d.caminhos[0];
  mostrarLocal();
};
$('#btLocalPadrao').onclick = () => { $('#novoLocal').value = ''; mostrarLocal(); };
$('#novoLocal').onchange = mostrarLocal;
try { $('#novoLocal').value = localStorage.getItem('studio_local_novo') || ''; } catch (e) { /* sem armazenamento */ }
mostrarLocal();

$('#btCriar').onclick = async () => {
  try {
    const corpo = { nome: $('#novoNome').value.trim(), local: $('#novoLocal').value.trim() };
    if (app.novasFotos) corpo.arquivos = app.novasFotos; else corpo.origem = $('#novaOrigem').value.trim();
    const r = await api('projetos', corpo);
    app.novasFotos = null;
    app.projeto = r.nome;
    toast(`Projeto criado. Copiando ${r.fotos} fotos…`);
    acompanharImportacao();
  } catch (e) { toast(e.message, true); }
};

function acompanharImportacao() {
  clearInterval(app.timerImport);
  app.timerImport = setInterval(async () => {
    const d = await api(prj());
    const im = d.importacao;
    if (!im) { clearInterval(app.timerImport); return; }
    if (im.erro) { $('#importacao').innerHTML = `<span class="erro">Erro ao copiar: ${esc(im.erro)}</span>`; clearInterval(app.timerImport); return; }
    $('#importacao').textContent = `Copiando fotos: ${im.feito} de ${im.total}`;
    if (im.feito >= im.total) {
      clearInterval(app.timerImport);
      $('#importacao').textContent = 'Fotos copiadas.';
      escolherProjeto(app.projeto);
    }
  }, 800);
}

// ------------------------------------------------------------------ 2. fotos

async function mostrarFotos() {
  await carregarProjeto();
  let f = app.dados.fotos;
  if (!f.analisado) {
    if (!app.dados.analise.rodando) await api(prj('analisar'), {});
    $('#resumoFotos').innerHTML = '<div class="metrica"><small>Lendo dados das fotos (GPS, câmera, altura)…</small><b id="anPct">0%</b></div>';
    const espera = setInterval(async () => {
      const d = await api(prj());
      const a = d.analise;
      if (a && a.total) $('#anPct') && ($('#anPct').textContent = Math.round(100 * a.feito / a.total) + '%');
      if (a && a.erro) { clearInterval(espera); toast('Erro ao ler as fotos: ' + a.erro, true); }
      if (d.fotos.analisado) { clearInterval(espera); app.dados = d; marcarPassos(); if (app.passo === 2) desenharFotos(); }
    }, 1000);
    return;
  }
  desenharFotos();
}

function desenharFotos() {
  const f = app.dados.fotos;
  const m = (t, v) => `<div class="metrica"><small>${t}</small><b>${v}</b></div>`;
  $('#resumoFotos').innerHTML = [
    m('Fotos', `${f.total}${f.com_gps < f.total ? ` <small class="aviso">(${f.total - f.com_gps} sem GPS)</small>` : ''}`),
    m('Câmera', esc(f.camera || '—')),
    m('Altura de voo', `${fmt(f.altura_mediana, 0)} m`),
    m('Resolução no terreno (GSD)', `≈ ${fmt(f.gsd_cm, 1)} cm/px`),
    m('Fotos oblíquas', f.obliquas),
    m('Posicionamento', f.rtk ? `RTK ${fmt(f.rtk.pct_fixas, 0)}% fixo${f.rtk.std_h_mediana != null ? ` <small>(${fmt(f.rtk.std_h_mediana * 100, 1)} / ${fmt((f.rtk.std_v_mediana || 0) * 100, 1)} cm)</small>` : ''}` : 'GPS comum'),
    m('Horário', `${esc((f.inicio || '').slice(11, 16))} – ${esc((f.fim || '').slice(11, 16))}`),
  ].join('');
  const mp = mapa('mapaFotos');
  mp.camadas.clearLayers();
  const pts = f.centros.map(([la, lo, n]) => L.circleMarker([la, lo], { radius: 3, color: '#ffd400', weight: 1, fillOpacity: .9 }).bindTooltip(n).addTo(mp.camadas));
  if (pts.length) mp.fitBounds(L.featureGroup(pts).getBounds().pad(0.1));
  roi.iniciar(mp);
}

// ------------------------------------------------------------------ área de interesse (desenho no mapa)

const roi = {
  mapa: null, camada: null, vertices: [], desenhando: false,

  iniciar(mp) {
    this.mapa = mp;
    if (!this.camada) {
      this.camada = L.layerGroup().addTo(mp);
      mp.on('click', (ev) => { if (this.desenhando) { this.vertices.push(ev.latlng); this.desenhar(); } });
    }
    this.desenhando = false;
    const salvo = (app.dados.roi && app.dados.roi.roi) || app.dados.estado.roi;
    this.vertices = salvo ? salvo.map(([a, b]) => L.latLng(a, b)) : [];
    this.desenhar();
    this.botoes();
  },

  desenhar() {
    this.camada.clearLayers();
    if (!this.vertices.length) return;
    const forma = this.vertices.length >= 3 && !this.desenhando ? L.polygon(this.vertices) : L.polyline(this.vertices);
    forma.setStyle({ color: '#029cfe', weight: 2.5, fillColor: '#90ec9e', fillOpacity: 0.18, dashArray: this.desenhando ? '6 4' : null }).addTo(this.camada);
    if (this.desenhando && this.vertices.length >= 3) L.polyline([this.vertices[this.vertices.length - 1], this.vertices[0]], { color: '#029cfe', weight: 1.5, dashArray: '2 6' }).addTo(this.camada);
    this.vertices.forEach((v, i) => {
      const m = L.marker(v, { draggable: true, icon: L.divIcon({ className: '', html: '<div class="vertice"></div>', iconSize: [0, 0] }) }).addTo(this.camada);
      m.on('drag', (ev) => { this.vertices[i] = ev.target.getLatLng(); forma.setLatLngs(this.vertices); });
      m.on('dragend', () => { this.desenhar(); if (!this.desenhando) this.salvar(); });
      m.on('contextmenu', () => {
        this.vertices.splice(i, 1);
        if (!this.desenhando && this.vertices.length < 3) { toast('A área precisa de 3 vértices ou mais.', true); this.vertices.splice(i, 0, v); return; }
        this.desenhar(); if (!this.desenhando) this.salvar();
      });
    });
  },

  botoes() {
    const tem = this.vertices.length >= 3;
    $('#btRoiDesenhar').hidden = this.desenhando;
    $('#btRoiDesenhar').textContent = tem ? 'Redesenhar área' : 'Desenhar área';
    $('#btRoiConcluir').hidden = !this.desenhando;
    $('#btRoiCancelar').hidden = !this.desenhando;
    $('#btRoiLimpar').hidden = this.desenhando || !tem;
    $('#dicaRoi').hidden = !this.desenhando;
    this.mapa.getContainer().style.cursor = this.desenhando ? 'crosshair' : '';
    const r = app.dados.roi || {};
    $('#roiInfo').textContent = this.desenhando ? `desenhando: ${this.vertices.length} vértice(s)`
      : tem && r.area_ha != null ? `${fmt(r.area_ha, 2)} ha · ${r.fotos_dentro} de ${r.fotos_total} fotos enxergam a área`
        : 'nenhuma — o voo inteiro será processado';
  },

  async salvar(limpar = false) {
    try {
      const r = await api(prj('roi'), { roi: limpar ? null : this.vertices.map((v) => [v.lat, v.lng]) });
      app.dados.roi = r; app.dados.estado.roi = r.roi;
      if (limpar) this.vertices = [];
      this.desenhar(); this.botoes();
    } catch (e) { toast(e.message, true); }
  },
};

$('#btRoiDesenhar').onclick = () => { roi.desenhando = true; roi.vertices = []; roi.desenhar(); roi.botoes(); };
$('#btRoiCancelar').onclick = () => roi.iniciar(roi.mapa);
$('#btRoiConcluir').onclick = async () => {
  if (roi.vertices.length < 3) { toast('Clique pelo menos 3 pontos no mapa.', true); return; }
  roi.desenhando = false;
  await roi.salvar();
  toast('Área de interesse salva.');
};
$('#btRoiLimpar').onclick = async () => { if (confirm('Remover a área de interesse? O voo inteiro passará a ser processado.')) await roi.salvar(true); };

function desenharRoiEm(mp) {
  const r = app.dados && app.dados.estado.roi;
  if (r) L.polygon(r, { color: '#029cfe', weight: 2, fill: false, dashArray: '6 4', interactive: false }).addTo(mp.camadas);
}

// ------------------------------------------------------------------ 3. pontos de controle

async function mostrarGcp() {
  await carregarProjeto();
  if (!app.dados.fotos.analisado) { toast('Aguarde a leitura das fotos (passo 2).', true); irPara(2); return; }
  const est = app.dados.estado;
  if (est.arquivo_gcp) $('#arqGcp').value = est.arquivo_gcp;
  $('#lnkExpGcp').href = '/api/' + prj('gcp/exportar', 'tipo=gcp');
  $('#lnkExpCsv').href = '/api/' + prj('gcp/exportar', 'tipo=csv');
  desenharTabelaPontos();
  desenharMapaGcp();
  if (app.pontoSel && est.pontos.some((p) => p.nome === app.pontoSel)) abrirPonto(app.pontoSel);
  else $('#areaMarcacao').innerHTML = '<p class="vazio">Selecione um ponto na tabela para marcar.</p>';
}

$('#epsg').onchange = () => { $('#lblEpsgOutro').hidden = $('#epsg').value !== 'outro'; };

$('#btImportar').onclick = async () => {
  let epsg = $('#epsg').value;
  if (epsg === 'outro') {
    epsg = $('#epsgOutro').value.trim().replace(/^epsg:/i, '');
    if (!/^\d{4,6}$/.test(epsg)) { toast('Informe um código EPSG válido (ex.: 31984).', true); return; }
  }
  if (app.dados.estado.pontos.length && !confirm('Importar vai substituir a lista atual de pontos (as marcações de pontos com o mesmo nome são mantidas). Dá para desfazer depois. Continuar?')) return;
  try {
    const r = await api(prj('gcp/importar'), { caminho: $('#arqGcp').value, epsg });
    aplicarRespostaGcp(r);
    toast(`${r.estado.pontos.length} pontos importados (${r.formato}).`);
    $('#avisosGcp').insertAdjacentHTML('afterbegin', (r.avisos || []).map((a) => `<div class="aviso">• ${esc(a)}</div>`).join(''));
  } catch (e) { toast(e.message, true); }
};

function aplicarRespostaGcp(r) {
  app.dados.estado = r.estado; app.dados.gcp = r.gcp; app.dados.desfazer = r.desfazer;
  desenharTabelaPontos(); desenharMapaGcp(); marcarPassos();
  if (r.mensagem) toast(r.mensagem);
}

async function acaoGcp(rota, corpo) {
  try {
    const r = await api(prj(rota), corpo || {});
    aplicarRespostaGcp(r);
    if (app.pontoSel && app.dados.estado.pontos.some((p) => p.nome === app.pontoSel)) await abrirPonto(app.pontoSel);
    else { app.pontoSel = null; $('#areaMarcacao').innerHTML = '<p class="vazio">Selecione um ponto na tabela para marcar.</p>'; }
    return r;
  } catch (e) { toast(e.message, true); }
}

$('#btDesfazer').onclick = () => acaoGcp('gcp/desfazer');
$('#btRefazer').onclick = () => acaoGcp('gcp/refazer');
$('#chkForaRoi').onchange = () => { desenharTabelaPontos(); desenharMapaGcp(); };

function pedirPonto(p) {
  const nome = prompt('Nome do ponto (sem espaços):', p ? p.nome : '');
  if (!nome) return null;
  const E = prompt('Coordenada E / Leste (m) — EPSG:' + app.dados.estado.epsg, p ? p.E : '');
  if (E === null) return null;
  const N = prompt('Coordenada N / Norte (m):', p ? p.N : '');
  if (N === null) return null;
  const H = prompt('Altitude (m):', p ? p.H : '');
  if (H === null) return null;
  return { original: p ? p.nome : null, nome: nome.trim(), E, N, H };
}

$('#btNovoPonto').onclick = () => {
  if (!app.dados.estado.pontos.length && !confirm('Ainda não há arquivo importado. O ponto será criado no sistema EPSG:' + app.dados.estado.epsg + '. Continuar?')) return;
  const d = pedirPonto(null);
  if (d) acaoGcp('gcp/ponto', d).then((r) => r && abrirPonto(d.nome));
};

function desenharTabelaPontos() {
  const est = app.dados.estado;
  const g = app.dados.gcp;
  const dz = app.dados.desfazer || {};
  $('#btDesfazer').disabled = !dz.desfazer;
  $('#btDesfazer').title = dz.desfazer ? `Desfazer: ${dz.desfazer} (Ctrl+Z)` : 'Nada para desfazer';
  $('#btRefazer').disabled = !dz.refazer;
  $('#btRefazer').title = dz.refazer ? `Refazer: ${dz.refazer} (Ctrl+Y)` : 'Nada para refazer';
  const temRoi = est.roi && est.parametros.usar_roi;
  const fora = est.pontos.filter((p) => p.na_roi === false).length;
  $('#chkForaRoi').parentElement.hidden = !temRoi || !fora;
  const mostrarFora = $('#chkForaRoi').checked;
  $('#avisosGcp').innerHTML = est.pontos.length
    ? `${g.prontos} de ${g.controle} pontos de controle prontos (3+ marcações).` +
      (temRoi && fora ? ` <span class="dica">${fora} ponto(s) fora da área de interesse não entram no processamento.</span>` : '') +
      g.avisos.map((a) => `<div class="aviso">• ${esc(a)}</div>`).join('')
    : 'Nenhum ponto importado ainda.';
  const visiveis = est.pontos.filter((p) => mostrarFora || p.na_roi !== false);
  if (!est.pontos.length) { $('#tabPontos').innerHTML = ''; return; }
  $('#tabPontos').innerHTML = `<thead><tr><th>Ponto</th><th class="num">Leste</th><th class="num">Norte</th><th class="num">Alt.</th><th class="num">Prec. H/V (cm)</th><th>Uso</th><th>Fotos</th><th></th></tr></thead><tbody>` +
    visiveis.map((p) => {
      const n = (est.marcas[p.nome] || []).length;
      const cls = p.papel === 'ignorar' ? '' : n >= 5 ? 'ok' : n > 0 ? 'pouco' : '';
      return `<tr data-p="${esc(p.nome)}" class="${p.nome === app.pontoSel ? 'sel' : ''} ${p.na_roi === false ? 'fora' : ''}" title="${esc(p.na_roi === false ? 'fora da área de interesse' : (p.motivo || ''))}">
        <td><b>${esc(p.nome)}</b>${p.na_roi === false ? ' <span class="etiqueta fora">fora</span>' : ''}</td>
        <td class="num">${fmt(p.E, 3)}</td><td class="num">${fmt(p.N, 3)}</td><td class="num">${fmt(p.H, 3)}</td>
        <td class="num">${p.prec_h == null ? '—' : fmt(p.prec_h * 100, 1)} / ${p.prec_v == null ? '—' : fmt(p.prec_v * 100, 1)}</td>
        <td><select data-papel="${esc(p.nome)}">
          <option value="controle" ${p.papel === 'controle' ? 'selected' : ''}>controle</option>
          <option value="checagem" ${p.papel === 'checagem' ? 'selected' : ''}>checagem</option>
          <option value="ignorar" ${p.papel === 'ignorar' ? 'selected' : ''}>ignorar</option></select></td>
        <td><span class="pilula ${cls}">${n}</span></td>
        <td class="acoes-linha"><button data-ed="${esc(p.nome)}" title="Editar coordenadas/nome">✎</button><button data-lp="${esc(p.nome)}" title="Limpar marcações deste ponto" ${n ? '' : 'disabled'}>⌫</button><button class="x" data-ex="${esc(p.nome)}" title="Excluir ponto">✕</button></td></tr>`;
    }).join('') + '</tbody>';
  $$('#tabPontos tbody tr').forEach((tr) => tr.onclick = (ev) => { if (!['SELECT', 'OPTION', 'BUTTON'].includes(ev.target.tagName)) abrirPonto(tr.dataset.p); });
  $$('#tabPontos select').forEach((s) => s.onchange = () => acaoGcp('gcp/papel', { ponto: s.dataset.papel, papel: s.value }));
  $$('#tabPontos [data-ed]').forEach((b) => b.onclick = () => {
    const d = pedirPonto(est.pontos.find((p) => p.nome === b.dataset.ed));
    if (d) { if (app.pontoSel === d.original) app.pontoSel = d.nome; acaoGcp('gcp/ponto', d); }
  });
  $$('#tabPontos [data-lp]').forEach((b) => b.onclick = () => { if (confirm(`Apagar todas as marcações de ${b.dataset.lp}? (dá para desfazer)`)) acaoGcp('gcp/limpar', { ponto: b.dataset.lp }); });
  $$('#tabPontos [data-ex]').forEach((b) => b.onclick = () => { if (confirm(`Excluir o ponto ${b.dataset.ex} e suas marcações? (dá para desfazer)`)) acaoGcp('gcp/excluir', { ponto: b.dataset.ex }); });
}

function desenharMapaGcp() {
  const mp = mapa('mapaGcp');
  mp.camadas.clearLayers();
  const f = app.dados.fotos;
  const camadas = [];
  f.centros.forEach(([la, lo]) => camadas.push(L.circleMarker([la, lo], { radius: 2, color: '#ffd400', weight: 0, fillOpacity: .7 }).addTo(mp.camadas)));
  const cores = { controle: '#90ec9e', checagem: '#029cfe', ignorar: '#999' };
  const mostrarFora = $('#chkForaRoi').checked;
  app.dados.estado.pontos.filter((p) => mostrarFora || p.na_roi !== false).forEach((p) => {
    camadas.push(L.circleMarker([p.lat, p.lon], { radius: 7, color: '#000', weight: 1.5, fillColor: p.na_roi === false ? '#ccc' : cores[p.papel], fillOpacity: 1 })
      .bindTooltip(p.nome, { permanent: true, direction: 'right', offset: [8, 0] })
      .on('click', () => abrirPonto(p.nome)).addTo(mp.camadas));
  });
  desenharRoiEm(mp);
  if (camadas.length) mp.fitBounds(L.featureGroup(camadas).getBounds().pad(0.05));
}

async function abrirPonto(nome) {
  app.pontoSel = nome;
  $$('#tabPontos tbody tr').forEach((tr) => tr.classList.toggle('sel', tr.dataset.p === nome));
  const r = await api(prj('candidatos', 'ponto=' + encodeURIComponent(nome)));
  app.cand = r.candidatos;
  const p = r.ponto;
  const area = $('#areaMarcacao');
  if (!app.cand.length) {
    area.innerHTML = `<h2>${esc(nome)}</h2><p class="vazio">Nenhuma foto cobre este ponto (pela posição GPS das fotos). Confira o sistema de coordenadas.</p>`;
    return;
  }
  const marcadas = app.cand.filter((c) => c.marcada).length;
  area.innerHTML = `
    <div class="visor-topo"><h2>${esc(nome)} <small class="dica">— ${marcadas} marcada(s), ${app.cand.length} foto(s) com o ponto</small></h2></div>
    <div class="galeria" id="galeria">${app.cand.map((c, i) => `
      <div class="mini ${c.marcada ? 'marcada' : ''}" data-i="${i}">
        <img loading="lazy" src="/api/${prj('foto', `nome=${encodeURIComponent(c.foto)}&cx=${c.marcada ? c.mx : c.px}&cy=${c.marcada ? c.my : c.py}&tam=900&saida=180`)}">
        <span>${esc(c.foto)}</span></div>`).join('')}</div>
    <div id="visorBox"></div>`;
  $$('#galeria .mini').forEach((m) => m.onclick = () => abrirFoto(+m.dataset.i));
  const prox = app.cand.findIndex((c) => !c.marcada);
  abrirFoto(prox >= 0 ? prox : 0);
}

// ------------------------------------------------------------------ visor de marcação (canvas: arrastar, zoom, cruzeta e minilupa)
//
// Coordenadas: (x, y) em pixels da foto original; s = pixels de tela por pixel da foto; (vx, vy) = ponto
// da foto no centro do visor. A imagem vem do servidor em recortes na resolução que o zoom pede.

const LUPA = 150;          // tamanho da minilupa (px de tela)
const LUPA_AMPLIA = 4;     // quanto a lupa amplia em relação à vista atual
const ZOOM_MAX = 16;       // px de tela por px da foto

function abrirFoto(i) {
  const c = app.cand[i];
  app.candSel = i;
  $$('#galeria .mini').forEach((m) => m.classList.toggle('atual', +m.dataset.i === i));
  app.visor = {
    c, mark: c.marcada ? { x: c.mx, y: c.my, salva: true } : null,
    vx: c.marcada ? c.mx : c.px, vy: c.marcada ? c.my : c.py, s: 1,
    img: null, pedido: 0, timer: null, mouse: null, arrasto: null,
  };
  $('#visorBox').innerHTML = `
    <div class="visor-topo">
      <b>${esc(c.foto)}</b>
      <div class="visor-botoes">
        <button id="vSentido" title="Trocar o sentido do arrasto"></button>
        <button id="vInteira" title="Ver a foto inteira (F)">⤢ Foto inteira</button>
        <button id="vPrevisao" title="Ir à posição prevista (C)">◎ Previsão</button>
        <button id="vMenos" title="Afastar (-)">－</button>
        <button id="vMais" title="Aproximar (+)">＋</button>
        <button id="vRemover" class="perigo" ${c.marcada ? '' : 'disabled'}>Remover</button>
        <button id="vSalvar" class="primario" disabled>Salvar (Enter)</button>
      </div>
    </div>
    <div class="visor2" id="visor"><canvas id="vCanvas"></canvas><canvas id="vLupa" width="${LUPA}" height="${LUPA}" hidden></canvas>
      <div class="visor-info" id="vInfo"></div></div>
    <div class="dica">Arraste para percorrer a foto (o sentido pode ser trocado no botão ⇄) · rodinha para zoom no cursor · <b>clique para marcar</b> o centro do alvo ·
      Shift + setas ajusta a marcação 1 pixel · Enter salva · Esc desfaz a marcação não salva. O círculo amarelo tracejado é a posição prevista.</div>`;
  const V = app.visor;
  V.canvas = $('#vCanvas');
  V.lupa = $('#vLupa');
  ajustarTamanhoVisor();
  V.s = V.larg / 500;  // começa mostrando ~500 px da foto: o alvo aparece com folga ao redor
  if (V.ro) V.ro.disconnect();
  V.ro = new ResizeObserver(() => { ajustarTamanhoVisor(); desenharVisor(); });
  V.ro.observe($('#visor'));

  const pos = (ev) => { const r = V.canvas.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; };
  V.canvas.onpointerdown = (ev) => {
    if (ev.button !== 0) return;
    V.canvas.setPointerCapture(ev.pointerId);
    const p = pos(ev);
    V.arrasto = { x: p.x, y: p.y, vx: V.vx, vy: V.vy, moveu: false };
  };
  V.canvas.onpointermove = (ev) => {
    const p = pos(ev);
    V.mouse = p;
    const a = V.arrasto;
    if (a) {
      if (!a.moveu && Math.hypot(p.x - a.x, p.y - a.y) > 4) a.moveu = true;
      if (a.moveu) {
        // sentido 1: a foto acompanha o mouse (pegar e puxar); -1: a vista anda para onde o mouse vai (lupa sobre a foto)
        V.vx = a.vx - sentidoArrasto() * (p.x - a.x) / V.s;
        V.vy = a.vy - sentidoArrasto() * (p.y - a.y) / V.s;
        pedirImagem();
      }
    }
    desenharVisor();
  };
  V.canvas.onpointerup = (ev) => {
    const a = V.arrasto;
    V.arrasto = null;
    if (a && !a.moveu) {
      const q = telaParaFoto(pos(ev));
      V.mark = { x: q.x, y: q.y, salva: false };
    }
    desenharVisor();
  };
  V.canvas.onpointerleave = () => { if (!V.arrasto) { V.mouse = null; desenharVisor(); } };
  V.canvas.onwheel = (ev) => { ev.preventDefault(); zoomEm(ev.deltaY < 0 ? 1.3 : 1 / 1.3, pos(ev)); };
  V.canvas.oncontextmenu = (ev) => ev.preventDefault();
  $('#vMais').onclick = () => zoomEm(1.6);
  $('#vMenos').onclick = () => zoomEm(1 / 1.6);
  $('#vInteira').onclick = verFotoInteira;
  const rotuloSentido = () => {
    $('#vSentido').textContent = sentidoArrasto() < 0 ? '⇄ Arrasto: vista segue o mouse' : '⇄ Arrasto: foto segue o mouse';
  };
  rotuloSentido();
  $('#vSentido').onclick = () => { guardar('studio_arrasto', sentidoArrasto() < 0 ? 'foto' : 'vista'); rotuloSentido(); };
  $('#vPrevisao').onclick = () => { V.vx = c.px; V.vy = c.py; V.s = Math.max(V.s, V.larg / 500); pedirImagem(); desenharVisor(); };
  $('#vSalvar').onclick = salvarMarca;
  $('#vRemover').onclick = removerMarca;
  pedirImagem(true);
  desenharVisor();
}

// Sentido do arrasto no visor, escolhido pelo usuário e lembrado no navegador.
// 'vista' (padrão): arrastar para a direita mostra o que está à direita, como mover uma lupa sobre a foto.
// 'foto': a foto acompanha o mouse, como pegar e puxar um papel (estilo Google Maps).
function sentidoArrasto() {
  let v = null;
  try { v = localStorage.getItem('studio_arrasto'); } catch (e) { /* sem armazenamento */ }
  return v === 'foto' ? 1 : -1;
}

function ajustarTamanhoVisor() {
  const V = app.visor;
  const caixa = $('#visor');
  if (!caixa || !V.canvas) return;
  const dpr = window.devicePixelRatio || 1;
  V.larg = caixa.clientWidth;
  V.alt = caixa.clientHeight;
  V.dpr = dpr;
  V.canvas.width = Math.round(V.larg * dpr);
  V.canvas.height = Math.round(V.alt * dpr);
}

function telaParaFoto(p) {
  const V = app.visor;
  return { x: V.vx + (p.x - V.larg / 2) / V.s, y: V.vy + (p.y - V.alt / 2) / V.s };
}

function fotoParaTela(x, y) {
  const V = app.visor;
  return { x: (x - V.vx) * V.s + V.larg / 2, y: (y - V.vy) * V.s + V.alt / 2 };
}

function limitesZoom() {
  const V = app.visor;
  return [Math.min(V.larg / V.c.w, V.alt / V.c.h) * 0.95, ZOOM_MAX];
}

function zoomEm(f, p) {
  const V = app.visor;
  p = p || { x: V.larg / 2, y: V.alt / 2 };
  const antes = telaParaFoto(p);
  const [min, max] = limitesZoom();
  V.s = Math.min(max, Math.max(min, V.s * f));
  V.vx = antes.x - (p.x - V.larg / 2) / V.s;  // o ponto sob o cursor fica parado
  V.vy = antes.y - (p.y - V.alt / 2) / V.s;
  pedirImagem();
  desenharVisor();
}

function verFotoInteira() {
  const V = app.visor;
  V.s = limitesZoom()[0];
  V.vx = V.c.w / 2;
  V.vy = V.c.h / 2;
  pedirImagem(true);
  desenharVisor();
}

// Pede ao servidor o recorte que cobre a vista (com folga) na resolução que o zoom precisa.
function pedirImagem(agora) {
  const V = app.visor;
  const metade = Math.max(V.larg, V.alt) / 2 / V.s;
  const img = V.img;
  const precisa = Math.min(1, V.s * (V.dpr || 1));  // px do recorte por px da foto (1 = resolução original)
  const cobre = img && Math.abs(V.vx - img.cx) + metade <= img.tam / 2 && Math.abs(V.vy - img.cy) + metade <= img.tam / 2;
  const nitido = img && img.saida / img.tam >= precisa * 0.85;
  if (cobre && nitido) return;
  clearTimeout(V.timer);
  V.timer = setTimeout(() => {
    const tam = Math.min(Math.max(V.c.w, V.c.h) * 1.1, Math.max(metade * 2 * 1.8, 256));
    const saida = Math.max(256, Math.min(2048, Math.round(tam * precisa * 1.15)));
    const cx = Math.round(V.vx), cy = Math.round(V.vy);
    const id = ++V.pedido;
    const el = new Image();
    el.onload = () => {
      if (id !== V.pedido || app.visor !== V) return;
      V.img = { el, cx, cy, tam, saida };
      desenharVisor();
    };
    el.src = '/api/' + prj('foto', `nome=${encodeURIComponent(V.c.foto)}&cx=${cx}&cy=${cy}&tam=${Math.round(tam)}&saida=${saida}`);
  }, agora ? 0 : 120);
}

function desenharVisor() {
  const V = app.visor;
  if (!V || !V.canvas) return;
  const g = V.canvas.getContext('2d');
  g.setTransform(V.dpr, 0, 0, V.dpr, 0, 0);
  g.fillStyle = '#10161d';
  g.fillRect(0, 0, V.larg, V.alt);
  if (V.img) {
    const { el, cx, cy, tam } = V.img;
    const o = fotoParaTela(cx - tam / 2, cy - tam / 2);
    g.imageSmoothingEnabled = V.s < 2;  // de perto, pixels nítidos ajudam a achar o centro do alvo
    g.drawImage(el, o.x, o.y, tam * V.s, tam * V.s);
  }
  // posição prevista
  const pv = fotoParaTela(V.c.px, V.c.py);
  g.save();
  g.setLineDash([6, 5]);
  g.lineWidth = 2;
  g.strokeStyle = 'rgba(255, 220, 0, 0.9)';
  g.beginPath(); g.arc(pv.x, pv.y, 28, 0, Math.PI * 2); g.stroke();
  g.restore();
  // marcação
  if (V.mark) desenharAlvo(g, fotoParaTela(V.mark.x, V.mark.y), V.mark.salva ? '#2dff6a' : '#ff3b3b', 14);
  // cruzeta seguindo o cursor
  if (V.mouse && !(V.arrasto && V.arrasto.moveu)) {
    const { x, y } = V.mouse;
    const linha = (x1, y1, x2, y2) => {
      g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2);
      g.lineWidth = 3; g.strokeStyle = 'rgba(0,0,0,0.55)'; g.stroke();
      g.lineWidth = 1; g.strokeStyle = 'rgba(255,255,255,0.95)'; g.stroke();
    };
    const vao = 7;  // vão no meio: o alvo fica visível sob a cruzeta
    linha(0, y + 0.5, x - vao, y + 0.5); linha(x + vao, y + 0.5, V.larg, y + 0.5);
    linha(x + 0.5, 0, x + 0.5, y - vao); linha(x + 0.5, y + vao, x + 0.5, V.alt);
    desenharLupa();
  } else {
    V.lupa.hidden = true;
  }
  V.canvas.style.cursor = V.arrasto && V.arrasto.moveu ? 'grabbing' : (V.mouse ? 'none' : 'default');
  const q = V.mouse ? telaParaFoto(V.mouse) : null;
  $('#vInfo').textContent = `zoom ${fmt(V.s, V.s < 1 ? 2 : 1)}×` + (q ? ` · x ${Math.round(q.x)} · y ${Math.round(q.y)}` : '') +
    (V.mark ? ` · marcação ${V.mark.salva ? 'salva' : 'NÃO salva'}` : '');
  $('#vSalvar').disabled = !V.mark || V.mark.salva;
}

function desenharAlvo(g, p, cor, r) {
  g.save();
  g.lineWidth = 3; g.strokeStyle = 'rgba(0,0,0,0.6)';
  g.beginPath(); g.arc(p.x, p.y, r, 0, Math.PI * 2); g.stroke();
  g.lineWidth = 1.5; g.strokeStyle = cor;
  g.beginPath(); g.arc(p.x, p.y, r, 0, Math.PI * 2); g.stroke();
  for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
    g.beginPath(); g.moveTo(p.x + dx * 3, p.y + dy * 3); g.lineTo(p.x + dx * (r + 6), p.y + dy * (r + 6));
    g.lineWidth = 3; g.strokeStyle = 'rgba(0,0,0,0.6)'; g.stroke();
    g.lineWidth = 1.5; g.strokeStyle = cor; g.stroke();
  }
  g.restore();
}

function desenharLupa() {
  const V = app.visor;
  const L = V.lupa;
  if (!V.img || !V.mouse) { L.hidden = true; return; }
  L.hidden = false;
  // posição: acima e à direita do cursor, trocando de lado perto das bordas
  let lx = V.mouse.x + 24, ly = V.mouse.y - LUPA - 24;
  if (lx + LUPA > V.larg) lx = V.mouse.x - LUPA - 24;
  if (ly < 0) ly = V.mouse.y + 24;
  L.style.left = lx + 'px';
  L.style.top = ly + 'px';
  const g = L.getContext('2d');
  const escala = Math.min(ZOOM_MAX * 2, Math.max(V.s * LUPA_AMPLIA, 2));  // px da lupa por px da foto
  const q = telaParaFoto(V.mouse);
  const { el, cx, cy, tam, saida } = V.img;
  const k = saida / tam;  // px do recorte por px da foto
  const lado = LUPA / escala;  // px da foto mostrados na lupa
  g.imageSmoothingEnabled = false;
  g.fillStyle = '#10161d';
  g.fillRect(0, 0, LUPA, LUPA);
  g.drawImage(el, (q.x - lado / 2 - (cx - tam / 2)) * k, (q.y - lado / 2 - (cy - tam / 2)) * k, lado * k, lado * k, 0, 0, LUPA, LUPA);
  if (V.mark) {
    const m = { x: (V.mark.x - q.x) * escala + LUPA / 2, y: (V.mark.y - q.y) * escala + LUPA / 2 };
    desenharAlvo(g, m, V.mark.salva ? '#2dff6a' : '#ff3b3b', 9);
  }
  // cruz central
  g.lineWidth = 1;
  g.strokeStyle = '#ff3b3b';
  g.beginPath();
  g.moveTo(LUPA / 2 + 0.5, LUPA / 2 - 12); g.lineTo(LUPA / 2 + 0.5, LUPA / 2 - 3);
  g.moveTo(LUPA / 2 + 0.5, LUPA / 2 + 3); g.lineTo(LUPA / 2 + 0.5, LUPA / 2 + 12);
  g.moveTo(LUPA / 2 - 12, LUPA / 2 + 0.5); g.lineTo(LUPA / 2 - 3, LUPA / 2 + 0.5);
  g.moveTo(LUPA / 2 + 3, LUPA / 2 + 0.5); g.lineTo(LUPA / 2 + 12, LUPA / 2 + 0.5);
  g.stroke();
  g.font = '11px Segoe UI, sans-serif';
  g.fillStyle = 'rgba(0,0,0,0.55)';
  g.fillRect(0, LUPA - 16, LUPA, 16);
  g.fillStyle = '#fff';
  g.fillText(`${fmt(escala, escala < 10 ? 1 : 0)}× · ${Math.round(q.x)}, ${Math.round(q.y)}`, 5, LUPA - 4);
}

// teclado do visor (chamado pelo atalho geral do passo 3)
function teclaVisor(ev) {
  const V = app.visor;
  if (!V || !$('#visor')) return false;
  const passo = ev.shiftKey ? 1 : null;
  const setas = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  if (ev.key in setas) {
    const [dx, dy] = setas[ev.key];
    if (passo && V.mark) {  // ajuste fino da marcação: 1 pixel da foto
      V.mark = { x: V.mark.x + dx, y: V.mark.y + dy, salva: false };
    } else {
      V.vx += dx * V.larg * 0.15 / V.s;
      V.vy += dy * V.alt * 0.15 / V.s;
      pedirImagem();
    }
    desenharVisor();
    return true;
  }
  if (ev.key === 'Enter' && V.mark && !V.mark.salva) { salvarMarca(); return true; }
  if (ev.key === 'Escape' && V.mark && !V.mark.salva) {
    V.mark = V.c.marcada ? { x: V.c.mx, y: V.c.my, salva: true } : null;
    desenharVisor();
    return true;
  }
  if (ev.key === '+' || ev.key === '=') { zoomEm(1.6); return true; }
  if (ev.key === '-') { zoomEm(1 / 1.6); return true; }
  const t = ev.key.toLowerCase();
  if (t === 'f') { verFotoInteira(); return true; }
  if (t === 'c') { $('#vPrevisao').click(); return true; }
  return false;
}

async function salvarMarca() {
  const v = app.visor;
  const c = app.cand[app.candSel];
  if (!v.mark) return;
  const r = await acaoGcp('gcp/marcar', { ponto: app.pontoSel, foto: c.foto, x: v.mark.x, y: v.mark.y });
  if (r) toast(`${app.pontoSel}: marcação salva em ${c.foto} (Ctrl+Z desfaz)`); // as previsões melhoram com a nova marcação
}

async function removerMarca() {
  const c = app.cand[app.candSel];
  await acaoGcp('gcp/marcar', { ponto: app.pontoSel, foto: c.foto, remover: true });
}

document.addEventListener('keydown', (ev) => {
  if (app.passo !== 3 || ['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
  const tecla = ev.key.toLowerCase();
  if ((ev.ctrlKey || ev.metaKey) && tecla === 'z' && !ev.shiftKey) { ev.preventDefault(); if (!$('#btDesfazer').disabled) $('#btDesfazer').click(); return; }
  if ((ev.ctrlKey || ev.metaKey) && (tecla === 'y' || (tecla === 'z' && ev.shiftKey))) { ev.preventDefault(); if (!$('#btRefazer').disabled) $('#btRefazer').click(); return; }
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  if (teclaVisor(ev)) ev.preventDefault();
});

// ------------------------------------------------------------------ 4. parâmetros

async function mostrarParametros() {
  await carregarProjeto();
  const par = app.dados.estado.parametros;
  $$('input[name=perfil]').forEach((r) => r.checked = r.value === par.perfil);
  $('#optDsm').checked = par.dsm; $('#optDtm').checked = par.dtm; $('#optGcp').checked = par.usar_gcp;
  $('#optGcp').disabled = !app.dados.estado.pontos.length;
  const rtk = (app.dados.fotos || {}).rtk;
  $('#blocoRtk').hidden = !rtk;
  if (rtk) {
    $('#optRtk').checked = par.usar_rtk !== false;
    $('#ondulacaoN').value = par.ondulacao_n ?? '';
    const sit = Object.entries(rtk.situacao).map(([k, v]) => `${v} ${k}`).join(', ');
    $('#infoRtk').innerHTML = `${sit} · precisão mediana informada pelo receptor: ${fmt((rtk.std_h_mediana || 0) * 100, 1)} cm (H) / ${fmt((rtk.std_v_mediana || 0) * 100, 1)} cm (V)` +
      (rtk.tipos_altitude.length ? ` · altitude: ${esc(rtk.tipos_altitude.join(', '))}` : '') +
      (rtk.usar ? '' : ' · <span class="aviso">menos de 90% das fotos com solução fixa: o RTK não será usado como referência.</span>');
  }
  const temRoi = !!app.dados.estado.roi;
  $('#optRoi').checked = temRoi && par.usar_roi; $('#optRoi').disabled = !temRoi;
  $('#optRoiFotos').checked = par.roi_filtrar_fotos; $('#optRoiFotos').disabled = !temRoi || !par.usar_roi;
  $('#optGpu').checked = !!par.gpu_extracao;
  // resolução: valor salvo ou sugerido pelo GSD do voo
  const sug = app.dados.sugestoes || {};
  $('#resOrto').value = par.res_orto || sug.res_orto || 5;
  $('#resMds').value = par.res_mds || sug.res_mds || 5;
  $('#resMdt').value = par.res_mdt || sug.res_mdt || 5;
  // classificação do solo
  const ter = app.dados.terrenos || [];
  $('#selTerreno').innerHTML = ter.map((t) => `<option value="${t.id}">${esc(t.nome)}</option>`).join('') + '<option value="personalizado">Personalizado…</option>';
  $('#selTerreno').value = par.terreno || 'urbano';
  const base = ter.find((t) => t.id === par.terreno) || ter.find((t) => t.id === 'urbano') || {};
  const s = par.smrf || base;
  $('#smrfWindow').value = s.window; $('#smrfSlope').value = s.slope; $('#smrfThreshold').value = s.threshold; $('#smrfScalar').value = s.scalar;
  $('#selMetodoMdt').value = par.mdt_metodo || 'csf';
  $('#selBordas').value = par.bordas || 'alta';
  $('#optModelo3d').checked = par.modelo_3d !== false;
  $('#optOrtoMalha3d').checked = !!par.orto_malha_3d;
  $('#optSoAjuste').checked = !!par.so_ajuste;
  $('#optSoloLaz').checked = par.solo_laz !== false;
  atualizarClassif();
  resumoParam();
}

function atualizarClassif() {
  const ter = app.dados.terrenos || [];
  const id = $('#selTerreno').value;
  const t = ter.find((x) => x.id === id);
  $('#smrfPers').hidden = id !== 'personalizado';
  if (t) { $('#smrfWindow').value = t.window; $('#smrfSlope').value = t.slope; $('#smrfThreshold').value = t.threshold; $('#smrfScalar').value = t.scalar; }
  $('.classif').style.opacity = $('#optDtm').checked ? 1 : 0.5;
  $('#infoTerreno').textContent = (t ? `CSF: tecido ${t.csf.resolution} m, rigidez ${t.csf.rigidness}. SMRF (ODM): janela ${t.window} m, declividade ${t.slope}, limiar ${t.threshold} m. ` : '') +
    'A janela precisa ser maior que a maior edificação ou objeto acima do terreno: se for pequena, telhados grandes viram "solo". ' +
    'Declividade e limiar maiores toleram terreno inclinado, mas podem incluir objetos baixos no solo.';
  const g = (app.dados.fotos || {}).gsd_cm;
  const r = { orto: +$('#resOrto').value, mds: +$('#resMds').value, mdt: +$('#resMdt').value };
  const abaixo = g ? Object.entries(r).filter(([, v]) => v < g * 0.95).map(([k]) => k.toUpperCase()) : [];
  $('#infoRes').innerHTML = (g ? `GSD do voo ≈ ${fmt(g, 1)} cm/pixel. Sugerido: ortomosaico ≈ GSD, MDS ≈ 2× e MDT ≈ 4× o GSD (o MDT vem do solo, que tem menos pontos). ` : '') +
    (abaixo.length ? `<span class="aviso">${abaixo.join(', ')} abaixo do GSD: o ODM limita ao GSD, não fica mais detalhado.</span> ` : '') +
    'O ODM gera MDS e MDT na mesma resolução; o mais grosso é reamostrado no final.';
}

function lerParametros() {
  const terreno = $('#selTerreno').value || 'urbano';
  return {
    perfil: ($$('input[name=perfil]').find((r) => r.checked) || {}).value || 'padrao',
    dsm: $('#optDsm').checked, dtm: $('#optDtm').checked, usar_gcp: $('#optGcp').checked,
    bordas: $('#selBordas').value || 'alta', modelo_3d: $('#optModelo3d').checked, orto_malha_3d: $('#optOrtoMalha3d').checked, so_ajuste: $('#optSoAjuste').checked,
    usar_rtk: $('#optRtk').checked, ondulacao_n: $('#ondulacaoN').value === '' ? null : +$('#ondulacaoN').value,
    usar_roi: $('#optRoi').checked, roi_filtrar_fotos: $('#optRoiFotos').checked, gpu_extracao: $('#optGpu').checked,
    res_orto: +$('#resOrto').value || null, res_mds: +$('#resMds').value || null, res_mdt: +$('#resMdt').value || null,
    terreno, mdt_metodo: $('#selMetodoMdt').value || 'csf', solo_laz: $('#optSoloLaz').checked,
    smrf: terreno === 'personalizado' ? { window: +$('#smrfWindow').value, slope: +$('#smrfSlope').value,
      threshold: +$('#smrfThreshold').value, scalar: +$('#smrfScalar').value } : null,
  };
}

$('#btResSugeridas').onclick = async () => {
  const s = app.dados.sugestoes || {};
  $('#resOrto').value = s.res_orto; $('#resMds').value = s.res_mds; $('#resMdt').value = s.res_mdt;
  await api(prj('parametros'), lerParametros()); await carregarProjeto(); atualizarClassif(); resumoParam();
};
$('#selTerreno').onchange = async () => { atualizarClassif(); await api(prj('parametros'), lerParametros()); await carregarProjeto(); resumoParam(); };
$('#selBordas').onchange = async () => { await api(prj('parametros'), lerParametros()); await carregarProjeto(); resumoParam(); };
$('#selMetodoMdt').onchange = async () => { await api(prj('parametros'), lerParametros()); await carregarProjeto(); resumoParam(); };

function resumoParam() {
  const par = lerParametros();
  const g = app.dados.gcp;
  const r = app.dados.roi || {};
  const usaRoi = par.usar_roi && app.dados.estado.roi;
  const fotos = usaRoi && par.roi_filtrar_fotos && r.fotos_dentro != null ? `${r.fotos_dentro} de ${app.dados.fotos.total} fotos` : `${app.dados.fotos.total} fotos`;
  const linhas = [`${fotos} · perfil <b>${({ rapido: 'Rápido', padrao: 'Padrão', alta: 'Alta qualidade' })[par.perfil]}</b>`];
  linhas.push(usaRoi ? `Área de interesse: ${fmt(r.area_ha, 2)} ha (os produtos são recortados nela)` : 'Sem área de interesse: o voo inteiro será processado.');
  if (par.usar_gcp && app.dados.estado.pontos.length) {
    linhas.push(`${g.prontos} pontos de controle prontos de ${g.controle}`);
    g.avisos.forEach((a) => linhas.push(`<span class="aviso">• ${esc(a)}</span>`));
  } else {
    linhas.push('<span class="aviso">Sem pontos de controle: o georreferenciamento usará só o GPS do drone (erro de metros).</span>');
  }
  const rtk = (app.dados.fotos || {}).rtk;
  if (rtk && rtk.usar && par.usar_rtk) {
    const comGcp = par.usar_gcp && app.dados.estado.pontos.length;
    linhas.push(`RTK em ${fmt(rtk.pct_fixas, 0)}% das fotos: ` + (comGcp ? 'ajuste conjunto com os pontos de controle.' :
      par.ondulacao_n != null ? `referência das fotos, altitude convertida com N = ${fmt(par.ondulacao_n, 2)} m.` :
      '<span class="aviso">referência só pelas fotos; confira se a altitude é elipsoidal (informe N) e meça pontos de checagem.</span>'));
  }
  if (app.dados.processado) linhas.push('<span class="aviso">Este projeto já foi processado; processar de novo substitui os resultados.</span>');
  $('#resumoParam').innerHTML = linhas.join('<br>');
  mostrarEstimativa();
}

const CORES_ETAPAS = ['#0f3657', '#029cfe', '#28b0e5', '#6cd8b6', '#90ec9e', '#5f8fb4', '#b6e3f7', '#3a6b8f', '#c8f2d0', '#1d7fb8', '#7fc8a9', '#9fb4c7', '#d7e3ec'];

async function mostrarEstimativa() {
  try {
    const e = await api(prj('estimativa'));
    const fim = new Date(Date.now() + e.total_s * 1000);
    $('#estTotal').textContent = '≈ ' + duracao(e.total_s);
    const etapas = e.etapas.filter((x) => x.s / e.total_s > 0.005);
    $('#estDetalhe').innerHTML = `
      ${e.bordas ? `<div class="dica" style="margin-bottom:6px"><b>Bordas do ortomosaico:</b> ${esc(e.bordas)}</div>` : ''}
      <div class="dica">Se começar agora, termina por volta de <b>${fim.toLocaleString('pt-BR', { weekday: 'short', hour: '2-digit', minute: '2-digit' })}</b>.
        ${e.fotos} fotos de ${fmt(e.mp, 1)} MP · ${e.conc} processos em paralelo · ${e.gpu ? 'placa de vídeo NVIDIA disponível' : 'sem placa de vídeo NVIDIA'} · ${esc(e.base)}.</div>
      <div class="est-barra">${etapas.map((x, i) => `<div style="width:${100 * x.s / e.total_s}%;background:${CORES_ETAPAS[i % CORES_ETAPAS.length]}" title="${esc(x.nome)}: ${duracao(x.s)}"></div>`).join('')}</div>
      <div class="est-legenda">${etapas.map((x, i) => `<span><i style="background:${CORES_ETAPAS[i % CORES_ETAPAS.length]}"></i>${esc(x.nome)} · ${duracao(x.s)}</span>`).join('')}</div>
      ${e.avisos.map((a) => `<div class="aviso" style="margin-top:6px">• ${esc(a)}</div>`).join('')}
      <div class="dica" style="margin-top:6px">Espaço em disco previsto: ~${fmt(e.disco_gb, 0)} GB. A estimativa é aproximada e se corrige sozinha durante o processamento.</div>`;
  } catch (err) { $('#estDetalhe').textContent = 'Não foi possível estimar: ' + err.message; }
}

$$('#p4 input').forEach((i) => i.onchange = async () => {
  $('#optRoiFotos').disabled = !$('#optRoi').checked;
  atualizarClassif();
  await api(prj('parametros'), lerParametros());
  await carregarProjeto();
  resumoParam();
});
$('#btIrProcessar').onclick = () => irPara(5);

// ------------------------------------------------------------------ 5. processamento

const NOME_ESTADO = { preparando: 'Preparando', rodando: 'Em andamento', concluido: 'Concluído', falhou: 'Falhou', cancelado: 'Cancelado', interrompido: 'Interrompido', nenhum: 'Nunca processado' };
const NOME_SIT = { feita: 'concluída', atual: 'em andamento', pendente: 'pendente', pulada: 'não se aplica', anterior: 'feita antes', falhou: 'falhou aqui', cancelado: 'cancelada aqui', interrompido: 'interrompida aqui' };

function duracao(seg) {
  if (seg == null) return '—';
  seg = Math.max(0, Math.round(seg));
  const h = Math.floor(seg / 3600), m = Math.floor((seg % 3600) / 60), s = seg % 60;
  return h ? `${h} h ${String(m).padStart(2, '0')} min` : m ? `${m} min ${String(s).padStart(2, '0')} s` : `${s} s`;
}
const hora = (t) => t ? new Date(t * 1000).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '—';
const dataHora = (t) => t ? new Date(t * 1000).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—';

async function mostrarProcessamento() {
  await carregarProjeto();
  $('#lnkLog').href = '/api/' + prj('log');
  atualizarProgresso();
}

async function iniciar(retomar) {
  if (!retomar && app.dados.processado && !confirm('Este projeto já tem resultados. Processar de novo vai substituí-los. Continuar?')) return;
  try {
    $('#btProcessar').disabled = true;
    await api(prj('processar'), Object.assign({}, app.dados.estado.parametros, { retomar }));
    toast(retomar ? 'Processamento retomado.' : 'Processamento iniciado.');
  } catch (e) { toast(e.message, true); }
  atualizarProgresso();
  atualizarIndicador();
}
$('#btProcessar').onclick = () => iniciar(false);
$('#btRetomar').onclick = () => iniciar(true);

$('#btCancelar').onclick = async () => {
  if (!confirm('Cancelar o processamento? Depois você pode retomar a partir da etapa em que parou.')) return;
  await api(prj('cancelar'), {});
  toast('Cancelando…');
  atualizarProgresso();
};

async function atualizarProgresso() {
  clearTimeout(app.timerProc);
  if (app.passo !== 5 || !app.projeto) return;
  let p;
  try { p = await api(prj('progresso')); } catch (e) { app.timerProc = setTimeout(atualizarProgresso, 4000); return; }
  const log = $('#logProc');
  const noFim = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
  const ativo = !!p.ativo;

  $('#barraPct').style.width = (p.pct || 0) + '%';
  let st;
  if (p.estado === 'nenhum') st = 'Pronto para iniciar.';
  else if (ativo) st = `${p.cancelando ? 'Cancelando… ' : ''}${p.etapa_nome} · ${p.pct}% · ${duracao(p.decorrido)}` +
    (p.restante_s != null ? ` · faltam ≈ ${duracao(p.restante_s)} (término ≈ ${hora(p.termino).slice(0, 5)})` : '');
  else if (p.estado === 'concluido') st = (p.alertas && p.alertas.length)
    ? `Concluído em ${duracao(p.decorrido)}, mas COM PROBLEMAS: ${p.alertas[0]}` : `Concluído em ${duracao(p.decorrido)}.`;
  else if (p.estado === 'interrompido') st = `Interrompido na etapa "${p.etapa_nome}" (o computador desligou ou o processo foi encerrado). Pode retomar dessa etapa.`;
  else if (p.estado === 'cancelado') st = `Cancelado na etapa "${p.etapa_nome}" após ${duracao(p.decorrido)}. Pode retomar dessa etapa.`;
  else st = `Falhou na etapa "${p.etapa_nome}" (código ${p.codigo}). Veja o registro abaixo; corrija e retome dessa etapa.`;
  $('#statusProc').innerHTML = `<span class="sit ${esc(p.estado)}">${NOME_ESTADO[p.estado] || p.estado}</span> ${esc(st)}` +
    (p.estado === 'concluido' && !ativo ? ' <button class="primario" id="btVerRes">Ver resultados →</button>' : '');
  if ($('#btVerRes')) $('#btVerRes').onclick = () => irPara(6);

  const m = (t, v) => `<div class="metrica"><small>${t}</small><b>${v}</b></div>`;
  $('#resumoProc').innerHTML = p.estado === 'nenhum' ? '' : [
    m('Início', dataHora(p.inicio)),
    m('Tempo', duracao(p.decorrido)),
    ...(ativo && p.restante_s != null ? [m('Restante (estimado)', '≈ ' + duracao(p.restante_s)), m('Término previsto', hora(p.termino).slice(0, 5))] : []),
    m('Perfil', ({ rapido: 'Rápido', padrao: 'Padrão', alta: 'Alta qualidade' })[p.perfil] || '—'),
    m('Fotos usadas', p.fotos_usadas != null ? `${p.fotos_usadas} de ${p.fotos_total}` : '—'),
    m('Área de interesse', p.roi ? 'sim' : 'não'),
    m('Marcações de GCP', p.gcp || 0),
  ].join('') + (p.retomada_de ? m('Retomado da etapa', esc(p.retomada_de)) : '');

  $('#tabEtapas').innerHTML = '<thead><tr><th>Etapa</th><th>Situação</th><th>Início</th><th class="num">Duração</th><th class="num">Previsto</th></tr></thead><tbody>' +
    (p.etapas || p.etapas_lista.map((e) => ({ nome: e.nome, situacao: 'pendente' }))).map((e) => `
      <tr><td>${esc(e.nome)}</td><td><span class="sit ${e.situacao}">${NOME_SIT[e.situacao] || e.situacao}</span></td>
      <td>${hora(e.inicio)}</td><td class="num ${e.duracao != null && e.previsto && e.duracao > e.previsto * 1.2 ? 'mais-lento' : ''}">${e.duracao != null ? duracao(e.duracao) : '—'}</td>
      <td class="num dica">${e.previsto && !['pulada', 'anterior'].includes(e.situacao) ? '≈ ' + duracao(e.previsto) : '—'}</td></tr>`).join('') + '</tbody>';

  const s = p.sistema || {};
  const medidor = (rot, val, max, txt) => {
    const pct = max ? Math.min(100, 100 * val / max) : 0;
    return `<div class="medidor ${pct > 90 ? 'alto' : ''}"><small><span>${rot}</span><span>${txt}</span></small><div class="trilho"><div style="width:${pct}%"></div></div></div>`;
  };
  $('#sistemaProc').innerHTML = [
    medidor('Processador', s.cpu || 0, 100, s.cpu == null ? 'medindo…' : `${fmt(s.cpu, 0)}%`),
    ...(s.gpu ? [medidor('Placa de vídeo (' + esc(s.gpu.nome.replace(/NVIDIA GeForce /, '')) + ')', s.gpu.uso, 100,
      `${fmt(s.gpu.uso, 0)}% · ${fmt(s.gpu.mem_usada_gb, 1)} de ${fmt(s.gpu.mem_total_gb, 0)} GB`)] : []),
    medidor('Memória', s.ram_usada_gb, s.ram_total_gb, `${fmt(s.ram_usada_gb, 1)} de ${fmt(s.ram_total_gb, 0)} GB`),
    medidor('Disco usado', s.disco_total_gb - s.disco_livre_gb, s.disco_total_gb, `${fmt(s.disco_livre_gb, 0)} GB livres`),
  ].join('') + (s.disco_livre_gb < 20 ? '<div class="aviso">Pouco espaço em disco: o processamento pode falhar.</div>' : '');

  $('#historicoProc').innerHTML = p.historico && p.historico.length
    ? '<table class="tabela"><thead><tr><th>Início</th><th>Resultado</th><th class="num">Duração</th><th>Fotos</th></tr></thead><tbody>' +
      p.historico.map((h) => `<tr><td>${dataHora(h.inicio)}</td><td><span class="sit ${esc(h.estado)}">${NOME_ESTADO[h.estado] || esc(h.estado)}</span>${h.retomada_de ? ' <small>(retomado)</small>' : ''}</td>
        <td class="num">${duracao((h.fim || 0) - (h.inicio || 0))}</td><td>${h.fotos_usadas ?? '—'}</td></tr>`).join('') + '</tbody></table>'
    : '<p class="dica">Nenhum processamento anterior.</p>';

  log.textContent = (p.log || []).join('\n');
  if (noFim) log.scrollTop = log.scrollHeight;
  $('#btProcessar').disabled = ativo;
  $('#btCancelar').disabled = !ativo || p.cancelando;
  $('#btRetomar').hidden = ativo || !p.pode_retomar;
  app.timerProc = setTimeout(atualizarProgresso, ativo ? 2000 : 8000);
  if (!ativo) carregarProjeto();
}

// ------------------------------------------------------------------ relatório

async function atualizarRelatorio() {
  clearTimeout(app.timerRel);
  if (app.passo !== 6 || !app.projeto) return;
  atualizarChecagem();
  const r = await api(prj('relatorio'));
  const t = r.trabalho, ex = r.existente;
  $('#btRelatorio').disabled = !!(t && t.rodando) || !app.dados.processado;
  $('#btRelatorio').textContent = ex ? 'Gerar de novo' : 'Gerar relatório';
  $('#btAbrirRelatorio').hidden = !ex;
  if (ex) $('#btAbrirRelatorio').onclick = () => api(prj('abrir'), { caminho: ex.arquivo }).catch((e) => toast(e.message, true));
  let msg = '';
  if (t && t.rodando) msg = `Gerando relatório… (${duracao(Date.now() / 1000 - t.inicio)})`;
  else if (t && t.erro) msg = `<span class="erro">Erro ao gerar: ${esc(t.erro)}</span>`;
  else if (ex) msg = `Último relatório: ${dataHora(ex.data)} · ${esc(ex.arquivo)}`;
  else if (!app.dados.processado) msg = 'Disponível depois do processamento.';
  $('#statusRelatorio').innerHTML = msg;
  if (t && t.rodando) app.timerRel = setTimeout(atualizarRelatorio, 2000);
}

$('#btRelatorio').onclick = async () => {
  try { await api(prj('relatorio'), {}); toast('Gerando relatório…'); } catch (e) { toast(e.message, true); }
  atualizarRelatorio();
};

async function atualizarChecagem() {
  clearTimeout(app.timerChk);
  if (app.passo !== 6 || !app.projeto) return;
  const r = await api(prj('checagem'));
  const t = r.trabalho, ex = r.existente;
  $('#btChecagem').disabled = !!(t && t.rodando);
  $('#btAbrirChecagem').hidden = !ex;
  if (ex) $('#btAbrirChecagem').onclick = () => api(prj('abrir'), { caminho: ex.arquivo }).catch((e) => toast(e.message, true));
  let msg = '';
  if (t && t.rodando) msg = `Gerando relatório de checagem… (${duracao(Date.now() / 1000 - t.inicio)})`;
  else if (t && t.erro) msg = `<span class="erro">Erro ao gerar: ${esc(t.erro)}</span>`;
  else if (ex) msg = `Último relatório de checagem: ${dataHora(ex.data)} · ${esc(ex.arquivo)}`;
  $('#statusChecagem').innerHTML = msg;
  if (t && t.rodando) app.timerChk = setTimeout(atualizarChecagem, 2000);
}

$('#btChecagem').onclick = async () => {
  try { await api(prj('checagem/relatorio'), {}); toast('Gerando relatório de checagem…'); } catch (e) { toast(e.message, true); }
  atualizarChecagem();
};

// ------------------------------------------------------------------ indicador global (cabeçalho)

async function atualizarIndicador() {
  clearTimeout(app.timerInd);
  try {
    const lista = await api('processamentos');
    const ativo = lista.find((p) => p.estado === 'rodando' || p.estado === 'preparando');
    const recente = lista.filter((p) => p.fim && Date.now() / 1000 - p.fim < 3600).sort((a, b) => b.fim - a.fim)[0];
    const ind = $('#indicadorProc');
    const alvo = ativo || recente;
    if (alvo) {
      ind.hidden = false;
      ind.className = 'indicador' + (ativo ? '' : alvo.estado === 'concluido' ? ' ok' : ' erro');
      ind.textContent = ativo ? `${alvo.projeto}: ${alvo.etapa_nome} (${alvo.pct}%)${alvo.restante_s != null ? ' · faltam ≈ ' + duracao(alvo.restante_s) : ''}`
        : `${alvo.projeto}: ${NOME_ESTADO[alvo.estado].toLowerCase()}`;
      ind.onclick = async () => { if (app.projeto !== alvo.projeto) { app.projeto = alvo.projeto; guardar('studio_projeto', alvo.projeto); await carregarProjeto(); } irPara(5); };
    } else ind.hidden = true;
    app.timerInd = setTimeout(atualizarIndicador, ativo ? 4000 : 15000);
  } catch (e) { app.timerInd = setTimeout(atualizarIndicador, 15000); }
}

// ------------------------------------------------------------------ 6. resultados

async function mostrarResultados() {
  await carregarProjeto();
  const r = await api(prj('resultados'));
  const m = (t, v) => `<div class="metrica"><small>${t}</small><b>${v}</b></div>`;
  const e = r.estat || {};
  const rc = r.resumo_checagem;
  $('#alertasRes').innerHTML = (r.alertas || []).length
    ? `<div class="caixa alerta-caixa"><h2>⚠ Problemas encontrados nos produtos</h2>${r.alertas.map((a) => `<div>• ${esc(a)}</div>`).join('')}</div>` : '';
  $('#metricasRes').innerHTML = r.limites ? [
    m('Resolução do ortomosaico', `${fmt(r.gsd_cm, 1)} cm/px`),
    m('Fotos alinhadas', e.fotos_alinhadas != null ? `${e.fotos_alinhadas} de ${e.fotos_total}` : '—'),
    m('Erro médio nos pontos de controle', e.gcp_erro_medio != null ? `${fmt(e.gcp_erro_medio * 100, 1)} cm` : '—'),
    m('Erro planimétrico conferido (RMSE)', rc ? `${fmt(rc.rmse_planimetrico * 100, 1)} cm` : '—'),
    m('Erro altimétrico conferido (RMSE)', rc && rc.rmse_H != null ? `${fmt(rc.rmse_H * 100, 1)} cm` : '—'),
    m('Sistema de coordenadas', esc(r.crs || '—')),
  ].join('') : '<p class="vazio">Ainda não há resultados. Processe o projeto no passo 5.</p>';

  $('#listaProdutos').innerHTML = r.produtos.map((p) => `
    <div class="produto"><div>${esc(p.nome)}<br><small>${esc(p.caminho)} · ${fmt(p.mb, 1)} MB</small></div>
    <button data-abrir="${esc(p.caminho)}">Abrir</button></div>`).join('') +
    `<div class="produto"><div>Pasta do projeto</div><button data-abrir="">Abrir pasta</button></div>`;
  $$('[data-abrir]').forEach((b) => b.onclick = () => api(prj('abrir'), { caminho: b.dataset.abrir }).catch((er) => toast(er.message, true)));

  const mp = mapa('mapaRes');
  mp.camadas.clearLayers();
  if (r.limites) {
    // visão geral leve + tiles em resolução total a partir de alguns níveis abaixo do nativo
    const v = Date.now();
    L.imageOverlay('/api/' + prj('orto/preview.png', 't=' + v), r.limites).addTo(mp.camadas);
    const nativo = r.zoom_nativo || 21;
    L.tileLayer('/api/' + prj('orto/tiles') + '/{z}/{x}/{y}.png?t=' + v, {
      minZoom: Math.max(nativo - 4, 14), maxZoom: 24, maxNativeZoom: nativo, bounds: L.latLngBounds(r.limites), tileSize: 256,
    }).addTo(mp.camadas);
    mp.fitBounds(r.limites);
  }
  atualizarRelatorio();
  desenharRoiEm(mp);
  r.pontos.filter((p) => p.papel !== 'ignorar').forEach((p) => L.circleMarker([p.lat, p.lon], { radius: 6, color: '#000', weight: 1.5, fillColor: p.papel === 'checagem' ? '#029cfe' : '#90ec9e', fillOpacity: 1 }).bindTooltip(p.nome).addTo(mp.camadas));

  const usaveis = r.pontos.filter((p) => p.papel !== 'ignorar');
  $('#selConferir').innerHTML = usaveis.map((p) => `<option value="${esc(p.nome)}">${esc(p.nome)} (${p.papel})</option>`).join('');
  $('#selConferir').onchange = () => conferir($('#selConferir').value);
  if (r.limites && usaveis.length) conferir(usaveis[0].nome);
  tabelaConferir(r.checagem, rc, r.pontos);
  carregarPrecisao(false);
  carregarTrueOrtho();
}

function conferir(nome) {
  const lado = 4, saida = 400;
  $('#conferir').innerHTML = `<div class="visor" id="vConf" style="max-width:400px"><img src="/api/${prj('orto/recorte', `ponto=${encodeURIComponent(nome)}&lado=${lado}&saida=${saida}`)}"><div class="previsto" style="left:50%;top:50%;width:24px;height:24px;margin:-12px 0 0 -12px"></div></div>
    <div class="dica">Recorte de ${lado} × ${lado} m. O círculo amarelo é a coordenada medida em campo; clique no centro do alvo.</div>`;
  $('#vConf').onclick = async (ev) => {
    const r = ev.currentTarget.getBoundingClientRect();
    const u = (ev.clientX - r.left) / r.width * saida, v = (ev.clientY - r.top) / r.height * saida;
    try {
      const res = await api(prj('checagem'), { ponto: nome, u, v, lado, saida });
      const d = await api(prj('resultados'));
      tabelaConferir(res.checagem, res.resumo_checagem, d.pontos);
      toast(`${nome}: conferido.`);
    } catch (e) { toast(e.message, true); }
  };
}

// ------------------------------------------------------------------ precisão (ET-CQDG)

const cm = (v, d = 1) => (v == null ? '—' : fmt(v * 100, d));

function blocoPrecisao(titulo, a, disc) {
  if (!a) return '';
  const linhas = a.pontos.map((n) => {
    const d = disc[n];
    const anom = a.anomalos.includes(n);
    return `<tr${anom ? ' class="aviso"' : ''}><td>${esc(n)}${anom ? ' ⚠' : ''}</td><td class="num">${d.fotos}</td><td class="num">${fmt(d.angulo, 0)}°</td>` +
      `<td class="num">${cm(d.dE)}</td><td class="num">${cm(d.dN)}</td><td class="num">${cm(Math.hypot(d.dE, d.dN))}</td><td class="num">${cm(d.dH)}</td></tr>`;
  }).join('');
  const t = a.tendencia;
  const tend = (k) => (t[k] ? `${cm(t[k][0])}${t[k][3] ? ' <b class="erro">tendência</b>' : ''}` : '—');
  const pec = (lista, rot) => `<tr><td>${rot}</td>${lista.map(([, c]) => `<td class="num">${esc(c || '—')}</td>`).join('')}</tr>`;
  const icone = { ok: '✔', aviso: '•', nao: '✖' };
  return `<h3 style="margin:14px 0 4px">${titulo} — ${a.n} ponto(s)${a.conclusivo ? '' : ' <span class="pilula">indicativo</span>'}</h3>
    <table class="tabela"><thead><tr><th>Ponto</th><th class="num">Fotos</th><th class="num">Ângulo</th><th class="num">ΔE (cm)</th><th class="num">ΔN (cm)</th><th class="num">Plani (cm)</th><th class="num">ΔH (cm)</th></tr></thead><tbody>${linhas}
    <tr><td colspan="3"><b>Média (viés)</b></td><td class="num">${tend('E')}</td><td class="num">${tend('N')}</td><td></td><td class="num">${tend('H')}</td></tr>
    <tr><td colspan="3"><b>EMQ</b></td><td class="num"><b>${cm(a.emq.E)}</b></td><td class="num"><b>${cm(a.emq.N)}</b></td><td class="num"><b>${cm(a.emq.plani)}</b></td><td class="num"><b>${cm(a.emq.H)}</b></td></tr>
    </tbody></table>
    <div class="nota">CE90 ${cm(a.ce90)} cm · LE90 ${cm(a.le90)} cm · distribuição: ${Object.entries(a.distribuicao || {}).map(([q, v]) => `${q} ${v}`).join(', ')}</div>
    <table class="tabela" style="margin-top:6px"><thead><tr><th>PEC-PCD</th>${a.pec_plani.map(([s]) => `<th class="num">1:${fmt(s, 0)}</th>`).join('')}</tr></thead><tbody>
    ${pec(a.pec_plani, 'Planimetria')}</tbody></table>
    ${a.pec_alti.length ? `<table class="tabela" style="margin-top:6px"><thead><tr><th>Equidistância</th>${a.pec_alti.map(([e]) => `<th class="num">${fmt(e, 1)} m</th>`).join('')}</tr></thead><tbody>${pec(a.pec_alti, 'Altimetria')}</tbody></table>` : ''}
    ${a.pec_sem_anomalos ? `<div class="nota">Sem os pontos anômalos: planimetria ${a.pec_sem_anomalos[0].map(([s, c]) => `1:${fmt(s, 0)} ${c}`).join(' · ')}</div>` : ''}
    <ul class="obs">${a.observacoes.map(([tipo, txt]) => `<li class="${tipo === 'nao' ? 'erro' : tipo === 'aviso' ? 'aviso' : 'ok'}">${icone[tipo] || '•'} ${esc(txt)}</li>`).join('')}</ul>`;
}

async function carregarPrecisao(calcular) {
  let r;
  try { r = await api(prj('precisao'), calcular ? {} : undefined); } catch (e) { $('#stPrecisao').textContent = e.message; return; }
  if (!r.disponivel) { $('#stPrecisao').textContent = 'Disponível depois do processamento.'; $('#btPrecisao').disabled = true; return; }
  $('#btPrecisao').disabled = r.rodando;
  $('#btPrecisao').textContent = r.resultado ? 'Recalcular' : 'Calcular';
  $('#stPrecisao').innerHTML = r.rodando ? 'Calculando (≈ 15 s)…' : r.erro ? `<span class="erro">Erro: ${esc(r.erro)}</span>` :
    (r.resultado && !r.valido ? '<span class="aviso">Pontos ou marcações mudaram desde o último cálculo: recalcule.</span>' : '');
  const res = r.resultado;
  $('#precisao').innerHTML = res ? (blocoPrecisao('Pontos de checagem (independentes)', res.checagem, res.discrepancias) ||
    '<p class="nota aviso" style="margin-top:10px">Nenhum ponto de checagem marcado: a exatidão do produto não foi medida de forma independente. ' +
    'No passo 3, mude o papel de alguns pontos para "checagem" (ideal: 20 ou mais, espalhados pela área) e marque-os nas fotos.</p>') +
    blocoPrecisao('Pontos de controle (resíduos do ajuste)', res.controle, res.discrepancias) : '';
  if (r.rodando) setTimeout(() => carregarPrecisao(false), 3000);
}
$('#btPrecisao').onclick = () => carregarPrecisao(true);

let temporizadorTrueOrtho = null;
async function carregarTrueOrtho(acao) {
  clearTimeout(temporizadorTrueOrtho);
  const modoVegetacao = $('#selModoVegetacao')?.value || 'padrao';
  let r;
  const caminho = acao ? prj('trueortho/' + acao) : prj('trueortho', 'modo=' + encodeURIComponent(modoVegetacao));
  const fachadaTransparente = !!$('#chkFachada')?.checked;
  try { r = await api(caminho, acao ? { modoVegetacao, fachadaTransparente } : undefined); } catch (e) { $('#stTrueOrtho').textContent = e.message; return; }
  const bt = $('#btTrueOrtho');
  if (!r.disponivel) { $('#stTrueOrtho').textContent = 'Disponível depois do processamento.'; bt.disabled = true; $('#btTrueOrthoCancelar').hidden = true; return; }
  const s = r.status || {};
  if (r.rodando && r.modoVegetacao) $('#selModoVegetacao').value = r.modoVegetacao;
  bt.disabled = r.rodando;
  $('#selModoVegetacao').disabled = r.rodando;
  $('#chkFachada').disabled = r.rodando;
  bt.textContent = r.existe ? 'Gerar de novo' : 'Gerar produto selecionado';
  $('#btTrueOrthoCancelar').hidden = !r.rodando;
  let txt = '';
  if (r.erro) txt = `<span class="erro">${esc(r.erro)}</span>`;
  else if (r.rodando) {
    const pct = s.blocos_total ? Math.round(100 * s.blocos_feitos / s.blocos_total) : 0;
    const modo = s.modo_vegetacao === 'hibrido' ? 'True Ortho híbrida' : 'True Ortho geométrica';
    txt = `${modo}: ${pct}% (${s.blocos_feitos || 0} de ${s.blocos_total || '?'} blocos, ${fmt((s.decorrido || 0) / 60, 1)} min)`;
  } else if (s.estado === 'cancelado') txt = r.existe ? 'Cancelado; o true ortho anterior foi mantido.' : 'Cancelado; nada foi gravado.';
  else if (s.estado === 'concluido') {
    const fachadas = s.pct_fachada > 0
      ? ` Faixas de fachadas quase verticais transparentes: ${fmt(s.pct_fachada, 2)}%.` : '';
    const hibrido = s.modo_vegetacao === 'hibrido'
      ? ` Textura ODM aplicada em ${fmt(s.pct_hibrido, 2)}% das células, nas copas classificadas como vegetação alta.` : '';
    txt = `<span class="ok">Concluído em ${fmt(s.decorrido / 60, 1)} min.</span> Sem foto (transparente): ${fmt(s.pct_sem_foto, 2)}% da área em ` +
      `${s.poligonos} polígonos de baixa confiança; ${fmt(s.pct_preenchido, 2)}% eram vazios pequenos e foram preenchidos pela vizinhança. ` +
      `${fachadas}${hibrido} Arquivo em <code>${esc(r.produto || 'true_ortho/true_ortho.tif')}</code> (veja em Produtos).`;
  }
  $('#stTrueOrtho').innerHTML = txt;
  if (r.rodando) temporizadorTrueOrtho = setTimeout(() => carregarTrueOrtho(), 3000);
}
$('#btTrueOrtho').onclick = () => carregarTrueOrtho('iniciar');
$('#btTrueOrthoCancelar').onclick = () => carregarTrueOrtho('cancelar');
$('#selModoVegetacao').onchange = () => carregarTrueOrtho();

function tabelaConferir(ch, rc, pontos) {
  const papel = Object.fromEntries(pontos.map((p) => [p.nome, p.papel]));
  const linhas = Object.entries(ch || {});
  if (!linhas.length) { $('#tabConferir').innerHTML = ''; return; }
  $('#tabConferir').innerHTML = `<table class="tabela" style="margin-top:10px"><thead><tr><th>Ponto</th><th>Uso</th><th class="num">ΔE (cm)</th><th class="num">ΔN (cm)</th><th class="num">ΔH (cm)</th></tr></thead><tbody>` +
    linhas.map(([n, d]) => `<tr><td>${esc(n)}</td><td>${esc(papel[n] || '')}</td><td class="num">${fmt(d.dE * 100, 1)}</td><td class="num">${fmt(d.dN * 100, 1)}</td><td class="num">${d.dH == null ? '—' : fmt(d.dH * 100, 1)}</td></tr>`).join('') +
    (rc ? `<tr><td colspan="2"><b>RMSE (${rc.n})</b></td><td class="num"><b>${fmt(rc.rmse_E * 100, 1)}</b></td><td class="num"><b>${fmt(rc.rmse_N * 100, 1)}</b></td><td class="num"><b>${rc.rmse_H == null ? '—' : fmt(rc.rmse_H * 100, 1)}</b></td></tr>` : '') +
    '</tbody></table>';
}

// ------------------------------------------------------------------ início

$$('#passos button').forEach((b) => b.onclick = () => irPara(+b.dataset.passo));
$$('[data-ir]').forEach((b) => b.onclick = () => irPara(+b.dataset.ir));

(async () => {
  atualizarIndicador();
  api('versao').then((v) => { $('#versao').textContent = 'v' + v.versao; $('#versao').title = v.odm ? 'OpenDroneMap ' + v.odm : ''; }).catch(() => {});
  api('atualizacao').then((a) => {
    if (!a.disponivel) return;
    const el = $('#avisoAtualizacao');
    el.textContent = `Versão ${a.remota} disponível — baixar`;
    el.href = a.url;
    el.hidden = false;
  }).catch(() => {});
  let salvo = null, passo = 1;
  try { salvo = localStorage.getItem('studio_projeto'); passo = +localStorage.getItem('studio_passo') || 1; } catch (e) { /* sem armazenamento */ }
  // endereço pode escolher a tela: ?projeto=nome&passo=3&ponto=P3 (atalhos, documentação e prints)
  const q = new URLSearchParams(location.search);
  if (q.get('projeto')) { salvo = q.get('projeto'); passo = +q.get('passo') || passo; }
  if (salvo) {
    const lista = await api('projetos');
    if (lista.some((p) => p.nome === salvo)) {
      app.projeto = salvo;
      await carregarProjeto();
      irPara(passo);
      if (passo === 3 && q.get('ponto')) {
        setTimeout(async () => {
          await abrirPonto(q.get('ponto'));
          if (q.get('foto') === 'marcada') {  // abre uma foto já marcada, em vez da próxima a marcar
            const i = app.cand.findIndex((c) => c.marcada);
            if (i >= 0) abrirFoto(i);
          }
          if (q.has('mira')) {  // mostra cruzeta e minilupa sobre o alvo (prints da documentação)
            setTimeout(() => {
              const c = $('#vCanvas');
              const V = app.visor;
              if (!c || !V) return;
              if (+q.get('mira') > 0) zoomEm(+q.get('mira'));
              const r = c.getBoundingClientRect();
              const alvo = V.mark ? fotoParaTela(V.mark.x, V.mark.y) : { x: r.width / 2, y: r.height / 2 };
              c.dispatchEvent(new PointerEvent('pointermove', { clientX: r.left + alvo.x + 4, clientY: r.top + alvo.y - 3, bubbles: true }));
            }, 1500);
          }
        }, 800);
      }
      return;
    }
  }
  irPara(1);
})();
