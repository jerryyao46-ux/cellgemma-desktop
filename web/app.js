/* CellGemma Desktop — dependency-free local scientific workbench. */
'use strict';

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const ACTIVE = new Set(['queued', 'running']);
  const KIND_LABELS = { download: '下载模型', load: '加载模型', predict: '细胞扰动推理' };
  const GROUP_LABELS = { cell: '细胞系', primary: '原代细胞', clinical: '临床微环境' };
  const DATASET_LABELS = { tahoe: 'Tahoe · 单细胞药物筛选', emeraldbay: 'EmeraldBay · 单细胞药物筛选', sciplex: 'SciPlex · 单细胞药物筛选', l1000: 'L1000 · 批量药物筛选', hepg2: 'HepG2 · CRISPRi', jurkat: 'Jurkat · CRISPRi', k562: 'K562 · CRISPRi', rpe1: 'RPE1 · CRISPRi', vcc: 'VCC · 干细胞 CRISPR', norman: 'Norman · 组合 CRISPRa', parse: 'Parse · PBMC 细胞因子', dong: 'Dong · PBMC 细胞因子', tisch: 'TISCH · 临床队列' };
  const state = {
    token: '', status: null, connected: false, datasets: [], group: 'cell', kind: 'chemical',
    view: 'workspace', activeJob: null, pollTimer: null, pollFailures: 0, pendingPrediction: null,
    requestBusy: false, cancelling: false, result: null, resultTab: 'difference', scatterSource: 'control',
    imports: { baseline: null, observed: null }, importing: new Set(), history: [], tablePage: 0,
    statusRequest: null, catalogRequest: null, resultRequest: 0, historyRequest: 0
  };

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
  }
  function finite(value) {
    if (value === null || value === undefined || value === '' || typeof value === 'boolean') return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }
  function fmt(value, digits = 3) {
    const number = finite(value);
    if (number === null) return '—';
    if (digits !== 0 && (Math.abs(number) >= 10000 || (Math.abs(number) > 0 && Math.abs(number) < 0.001))) return number.toExponential(2);
    return number.toLocaleString('zh-CN', { maximumFractionDigits: digits });
  }
  function displayWarning(value) {
    const text = String(value);
    if (text === "Duplicate signed genes were deduplicated by first occurrence, following the official Space's parser.") return '检测到重复的带方向基因，已遵循官方 Space 解析规则保留首次出现项并去重。';
    if (text === 'Mean control averages already-normalized log1p profiles; it is not raw-count pseudobulking and may combine biological contexts.') return '参考对照均值是在已归一化的 log1p 表达空间中求平均，并非原始计数的伪批量汇总，且可能混合不同生物背景。';
    const budget = text.match(/^Generation reached the requested (\d+)-token limit without an EOS token\./);
    if (budget) return `生成达到本次 ${fmt(Number(budget[1]), 0)} token 上限，尚未输出结束标记 EOS。该上限低于官方评估的 8,192 tokens；表达解码器使用截断后的方向排序与计数。`;
    if (text.startsWith('Generation reached the official 8192-token generation budget without an EOS token.')) return '生成达到官方 8,192 token 预算，尚未输出结束标记 EOS。虽然预算与官方评估一致，本次仍因长度上限截断，而非自然结束；表达解码器使用截断后的方向排序与计数。';
    if (text.startsWith('Generation reached')) return '生成达到设定上限，基因排名被截断；重构使用当前实际排名和计数。';
    return text;
  }
  function bytes(value) {
    const number = finite(value);
    if (number === null || number < 0) return '—';
    if (number === 0) return '0 B';
    const unit = Math.min(4, Math.floor(Math.log(number) / Math.log(1024)));
    return `${fmt(number / (1024 ** unit), unit ? 2 : 0)} ${['B', 'KiB', 'MiB', 'GiB', 'TiB'][unit]}`;
  }
  function icon(name, extra = '') { return `<svg class="icon ${extra}" aria-hidden="true"><use href="#i-${name}"/></svg>`; }
  function errorMessage(error) { return error instanceof Error ? error.message : String(error || '请求未完成，请稍后重试'); }
  function active() { return !!state.activeJob && ACTIVE.has(state.activeJob.status); }
  function setText(id, value) { const el = $(id); if (el) el.textContent = value ?? '—'; }
  function groupFor(dataset) {
    const group = String(dataset.group || '').toLowerCase();
    if (/clinical|tme|临床/.test(group)) return 'clinical';
    if (/primary|cytokine|原代/.test(group) || ['parse', 'dong'].includes(dataset.id)) return 'primary';
    return 'cell';
  }
  function dateLabel(value) {
    if (!value) return '时间未记录';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false });
  }
  function perturbationLabel(value) {
    if (!value || typeof value !== 'object') return String(value || '未记录');
    return value.name || (Array.isArray(value.genes) ? value.genes.join(', ') : '') || value.treatment || '未记录';
  }
  function datasetLabel(id) { return DATASET_LABELS[id] || state.datasets.find(item => item.id === id)?.label || id || '未记录'; }
  function kindFor(dataset) {
    if (!dataset) return 'chemical';
    if (['chemical', 'genetic', 'cytokine', 'clinical'].includes(dataset.group)) return dataset.group;
    if (['hepg2', 'jurkat', 'k562', 'rpe1', 'vcc', 'norman'].includes(dataset.id)) return 'genetic';
    return groupFor(dataset) === 'primary' ? 'cytokine' : groupFor(dataset) === 'clinical' ? 'clinical' : 'chemical';
  }

  function setTheme(theme, persist = true) {
    const value = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.theme = value;
    document.documentElement.style.colorScheme = value;
    if (persist) { try { localStorage.setItem('cellgemma.theme', value); } catch (_) { /* Optional preference. */ } }
    const button = $('#theme-toggle');
    if (button) {
      button.setAttribute('aria-pressed', String(value === 'dark'));
      button.setAttribute('aria-label', value === 'dark' ? '切换浅色主题' : '切换深色主题');
      button.title = button.getAttribute('aria-label');
    }
    setText('#theme-label', value === 'dark' ? '深色' : '浅色');
  }

  function focusResults(force) {
    const focused = typeof force === 'boolean' ? force : !document.body.classList.contains('results-focused');
    document.body.classList.toggle('results-focused', focused);
    $('#focus-results')?.setAttribute('aria-pressed', String(focused));
    setText('#focus-label', focused ? '退出专注' : '专注结果');
    if (focused) $('#results-panel')?.focus({ preventScroll: true });
    if (state.result) requestAnimationFrame(() => renderAnalysis());
  }

  async function openLatestResult() {
    const button = $('#open-latest-result');
    if (button) button.disabled = true;
    try {
      await loadHistory(false);
      if (!state.history.length) return toast('还没有完成的结果。先定义一次实验，或导入匹配的真实对照。', 'warning');
      await openResult(state.history[0].id);
    } catch (error) { toast(errorMessage(error), 'error'); }
    finally { if (button) button.disabled = !state.history.length; }
  }

  function readSessionToken() {
    const hash = new URLSearchParams(location.hash.replace(/^#/, ''));
    let token = hash.get('token') || '';
    try {
      if (token) sessionStorage.setItem('cellgemma.session', token);
      else token = sessionStorage.getItem('cellgemma.session') || '';
    } catch (_) { /* A restricted embedded webview can still use the hash token. */ }
    if (hash.has('token')) {
      hash.delete('token');
      const remainder = hash.toString();
      history.replaceState(null, '', `${location.pathname}${location.search}${remainder ? `#${remainder}` : ''}`);
    }
    return token;
  }

  async function api(path, options = {}) {
    if (!state.token) throw new Error('未找到本地会话。请从 CellGemma Desktop 启动器重新打开工作台。');
    const { method = 'GET', body, binary = false, responseType = 'json', timeout = 45000 } = options;
    const controller = new AbortController();
    const timer = timeout > 0 ? setTimeout(() => controller.abort(), timeout) : null;
    const headers = { 'X-Session-Token': state.token };
    if (body !== undefined) headers['Content-Type'] = binary ? 'application/octet-stream' : 'application/json';
    try {
      const response = await fetch(path, {
        method, headers, body: body === undefined ? undefined : binary ? body : JSON.stringify(body),
        signal: controller.signal, cache: 'no-store', credentials: 'same-origin'
      });
      if (!response.ok) {
        let message = `本地服务返回 HTTP ${response.status}`;
        try {
          const data = await response.json();
          const detail = data.error || data.detail || data.message;
          if (detail) message = typeof detail === 'string' ? detail : JSON.stringify(detail);
        } catch (_) { /* Keep the status code if a proxy returned non-JSON. */ }
        const error = new Error(message);
        error.status = response.status;
        throw error;
      }
      if (responseType === 'blob') return await response.blob();
      return await response.json();
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('本地服务响应超时。任务可能仍在运行，请刷新状态后查看。');
      if (error instanceof TypeError) throw new Error('本地服务连接中断。请确认 CellGemma Desktop 仍在运行，再刷新状态。');
      throw error;
    } finally { if (timer) clearTimeout(timer); }
  }

  function toast(message, type = 'success', duration = 6500) {
    const item = document.createElement('div');
    item.className = `toast ${type}`;
    item.setAttribute('role', type === 'error' ? 'alert' : 'status');
    item.innerHTML = `${icon(type === 'success' ? 'check' : 'info')}<span>${escapeHtml(message)}</span><button type="button" aria-label="关闭通知">${icon('close')}</button>`;
    $('button', item).addEventListener('click', () => item.remove());
    $('#toast-region').append(item);
    while ($('#toast-region').children.length > 4) $('#toast-region').firstElementChild.remove();
    if (duration) setTimeout(() => item.remove(), duration);
  }

  function showConnectionError(error) {
    state.connected = false;
    const banner = $('#connection-banner');
    banner.hidden = false;
    banner.innerHTML = `${escapeHtml(errorMessage(error))}<button type="button">重新连接</button>`;
    $('button', banner).addEventListener('click', reconnect);
    renderStatus();
  }

  function switchView(view) {
    if (!['workspace', 'history', 'model'].includes(view)) return;
    state.view = view;
    if (view !== 'workspace') focusResults(false);
    $$('.page-view').forEach(el => { el.hidden = el.id !== `view-${view}`; });
    $$('.nav-item').forEach(el => {
      const selected = el.dataset.view === view;
      el.classList.toggle('active', selected);
      if (selected) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
    });
    setText('#breadcrumb-current', { workspace: '细胞扰动推理', history: '运行记录', model: '模型与环境' }[view]);
    if (view === 'history') loadHistory();
    if (view === 'model') refreshStatus().catch(showConnectionError);
  }

  function modelState() {
    const model = state.status?.model || {};
    if (!state.connected) return { title: '服务未连接', detail: '请检查本地启动器', tone: 'error' };
    if (active()) {
      const kind = state.activeJob.kind;
      return { title: kind === 'download' ? '模型下载中' : kind === 'load' ? '模型加载中' : '模型运行中', detail: state.cancelling ? '正在取消当前任务' : KIND_LABELS[kind] || '任务进行中', tone: 'busy' };
    }
    if (model.loaded) return { title: '模型已就绪', detail: `本地 · ${String(model.device || '已加载').toUpperCase()}`, tone: 'ready' };
    if (model.downloaded) return { title: '模型已下载', detail: '加载权重后即可推理', tone: '' };
    return { title: '模型未下载', detail: '准备本地推理环境', tone: '' };
  }

  function renderStatus() {
    const model = state.status?.model || {};
    const status = modelState();
    setText('#side-model-title', status.title);
    setText('#side-model-detail', status.detail);
    setText('#run-model-status', `${status.title}${model.loaded && !active() ? ` · ${String(model.device || '').toUpperCase()}` : ''}`);
    ['#side-model-dot', '#run-model-dot'].forEach(id => { $(id).className = `status-dot ${status.tone}`; });
    $('#connection-status').innerHTML = `<span class="status-dot ${state.connected ? 'ready' : 'error'}"></span>${state.connected ? '本地服务已连接' : '服务未连接'}`;
    const version = state.status?.app_version;
    setText('#sidebar-version', version ? `v${version}` : 'Windows');
    setText('#footer-version', version ? `v${version}` : '');
    const button = $('#run-prediction');
    button.disabled = !state.connected || active() || state.requestBusy || state.importing.size > 0 || !state.datasets.length;
    let label = '运行扰动推理';
    let hint = '在当前设备上执行真实模型推理';
    if (!state.connected) { label = '等待本地服务'; hint = '从桌面启动器打开工作台以连接服务'; }
    else if (state.importing.size) { label = '表达数据导入中'; hint = '数据解析完成后可运行推理'; }
    else if (active()) { label = state.cancelling ? '正在取消任务…' : KIND_LABELS[state.activeJob.kind] + '中…'; hint = '长运算可随时请求取消'; }
    else if (state.requestBusy) { label = '正在提交…'; hint = '等待本地服务确认'; }
    else if (!model.downloaded) { label = '下载模型，准备推理'; hint = '首次使用先下载官方模型文件'; }
    else if (!Number(state.datasets.find(item => item.id === $('#dataset').value)?.cell_count) && !state.imports.baseline) { label = '导入对照，准备推理'; hint = '所选解码器需导入真实对照表达数据'; }
    else if (!model.loaded) { label = '加载模型并运行'; hint = '加载权重后自动开始本次推理'; }
    setText('#run-prediction span', label);
    setText('#run-hint', hint);
    $('#device').disabled = active() || state.requestBusy;
    const busy = !state.connected || active() || state.requestBusy;
    $('#download-model').disabled = busy;
    $('#download-source').disabled = busy;
    $('#download-model').innerHTML = `${icon(model.downloaded ? 'refresh' : 'download')}${model.downloaded ? '校验与修复' : '下载模型'}`;
    $('#load-model').disabled = busy || !model.downloaded || !!model.loaded;
    $('#unload-model').disabled = busy || !model.loaded;
    $('#model-device-select').disabled = busy || !!model.loaded;
    setText('#model-state-badge', status.title);
    $('#model-state-badge').className = `badge ${status.tone}`;
    setText('#model-path', model.path || '尚未读取');
    setText('#model-size', model.total_bytes ? `${bytes(model.download_bytes)} / ${bytes(model.total_bytes)}` : bytes(model.download_bytes));
    setText('#model-device', model.loaded ? String(model.device || '已加载').toUpperCase() : '尚未加载至内存');
    const env = state.status?.environment || {};
    const environment = [
      ['Python', env.python], ['PyTorch', env.torch], ['Transformers', env.transformers],
      ['CUDA 设备检测', env.cuda === true ? '检测到 NVIDIA 设备' : env.cuda === false ? '未检测到可用设备' : env.cuda],
      ['GPU', env.gpu], ['系统内存', finite(env.ram_gb) === null ? null : `${fmt(env.ram_gb, 1)} GiB`]
    ];
    $('#environment-list').innerHTML = environment.map(([labelText, value]) => `<div><dt>${escapeHtml(labelText)}</dt><dd>${escapeHtml(value || '—')}</dd></div>`).join('');
  }

  async function refreshStatus() {
    if (state.statusRequest) return state.statusRequest;
    state.statusRequest = (async () => {
      const status = await api('/api/status');
      state.status = status;
      state.connected = true;
      $('#connection-banner').hidden = true;
      if (status.active_job && ACTIVE.has(status.active_job.status) && !active()) watchJob(status.active_job.id, status.active_job);
      renderStatus();
      return status;
    })();
    try { return await state.statusRequest; }
    finally { state.statusRequest = null; }
  }

  async function loadCatalog() {
    if (state.catalogRequest) return state.catalogRequest;
    state.catalogRequest = (async () => {
      const data = await api('/api/catalog');
      if (!Array.isArray(data.datasets)) throw new Error('数据集目录格式异常，请检查本地服务版本。');
      state.datasets = data.datasets;
      if (!state.datasets.some(item => groupFor(item) === state.group) && state.datasets.length) state.group = groupFor(state.datasets[0]);
      renderCatalog();
      renderStatus();
    })();
    try { await state.catalogRequest; }
    finally { state.catalogRequest = null; }
  }

  function renderCatalog(preferredId = '') {
    const select = $('#dataset');
    const previous = preferredId || select.value;
    const datasets = state.datasets.filter(item => groupFor(item) === state.group);
    select.innerHTML = datasets.length ? datasets.map(item => `<option value="${escapeHtml(item.id)}">${escapeHtml(datasetLabel(item.id))}</option>`).join('') : '<option value="">当前类别暂无可用数据集</option>';
    select.disabled = !datasets.length;
    if (datasets.some(item => item.id === previous)) select.value = previous;
    $$('.context-tab').forEach(button => {
      const selected = button.dataset.group === state.group;
      button.classList.toggle('active', selected);
      button.setAttribute('aria-selected', String(selected));
      button.setAttribute('tabindex', selected ? '0' : '-1');
    });
    setText('#catalog-caption', `${state.datasets.length} 个模型上下文 · ${GROUP_LABELS[state.group]}`);
    renderControls();
  }

  function renderControls() {
    const dataset = state.datasets.find(item => item.id === $('#dataset').value);
    const control = $('#control-index');
    const sameDataset = control.dataset.context === dataset?.id;
    const previous = sameDataset && control.dataset.hasCells === 'true' ? control.value : '0';
    const cells = Array.isArray(dataset?.cells) ? dataset.cells.filter(cell => Number(cell.index) !== -1) : [];
    control.innerHTML = cells.length ? '<option value="-1">参考对照均值 · log-space mean</option>' + cells.map(cell => `<option value="${escapeHtml(cell.index)}">${escapeHtml(cell.label ?? `对照细胞 ${cell.index}`)}</option>`).join('') : '<option value="-1">当前无参考对照</option>';
    if (cells.some(cell => String(cell.index) === previous) || (previous === '-1' && sameDataset)) control.value = previous;
    else if (cells.length) control.value = String(cells[0].index);
    control.dataset.context = dataset?.id || '';
    control.dataset.hasCells = String(cells.length > 0);
    control.disabled = !!state.imports.baseline || !cells.length;
    setText('#dataset-size', dataset?.cell_count ? `${Number(dataset.cell_count).toLocaleString('zh-CN')} 个对照` : dataset && ['tahoe', 'k562'].includes(dataset.id) && !state.status?.model?.downloaded ? '下载后提供对照' : '需自有对照');
    control.title = '参考对照均值是官方已归一化对照在 log 空间中的均值，并非原始计数求和的 pseudobulk。';
    if (dataset) setPerturbation(kindFor(dataset), false);
    renderControlHelp();
    renderStatus();
  }

  function renderControlHelp() {
    const dataset = state.datasets.find(item => item.id === $('#dataset').value);
    const help = $('#control-help');
    let message = '';
    if (state.imports.baseline) message = '本次使用已导入的真实对照表达，覆盖参考对照选择。';
    else if (dataset && !Number(dataset.cell_count)) message = ['tahoe', 'k562'].includes(dataset.id) && !state.status?.model?.downloaded ? '下载模型后读取官方参考对照；也可导入自有表达数据。' : '此解码器需导入真实对照 CSV / TSV / H5AD。';
    else if ($('#control-index').value === '-1') message = '参考均值在 log 空间计算，可能混合多个细胞背景；明确细胞背景时优先选择单个参考对照。';
    help.hidden = !message;
    help.textContent = message;
    help.classList.toggle('reference-warning', !state.imports.baseline);
  }

  function setGroup(group) {
    state.group = group;
    renderCatalog();
  }

  function setPerturbation(kind, syncDataset = true) {
    state.kind = kind;
    $$('[data-kind]').forEach(button => {
      const selected = button.dataset.kind === kind;
      button.classList.toggle('active', selected);
      button.setAttribute('aria-selected', String(selected));
      button.setAttribute('tabindex', selected ? '0' : '-1');
    });
    $$('[data-perturb-panel]').forEach(panel => { panel.hidden = panel.dataset.perturbPanel !== kind; });
    $('#example-row').hidden = !['chemical', 'genetic'].includes(kind);
    setText('#example-caption', kind === 'genetic' ? 'K562 · MYC' : 'Tahoe · Panobinostat');
    if (syncDataset && state.datasets.length) {
      const current = state.datasets.find(item => item.id === $('#dataset').value);
      if (!current || kindFor(current) !== kind) {
        const preferredId = kind === 'genetic' ? 'k562' : kind === 'chemical' ? 'tahoe' : kind === 'cytokine' ? 'parse' : 'tisch';
        const target = state.datasets.find(item => item.id === preferredId && kindFor(item) === kind) || state.datasets.find(item => kindFor(item) === kind);
        if (target) { state.group = groupFor(target); renderCatalog(target.id); }
      }
    }
  }

  function fillOfficialExample() {
    const genetic = state.kind === 'genetic';
    const datasetId = genetic ? 'k562' : 'tahoe';
    const dataset = state.datasets.find(item => item.id === datasetId);
    if (!dataset) { toast('数据集目录尚未就绪，请先连接本地服务。', 'warning'); return; }
    if (state.importing.size) { toast('请等当前表达数据导入完成后再填入示例参数。', 'warning'); return; }
    state.imports.baseline = null;
    state.imports.observed = null;
    renderImport('baseline'); renderImport('observed');
    state.group = groupFor(dataset);
    renderCatalog(datasetId);
    if (dataset.cells?.some(cell => Number(cell.index) === 0)) $('#control-index').value = '0';
    if (genetic) $('#genetic-genes').value = 'MYC';
    else {
      $('#chemical-name').value = 'Panobinostat';
      $('#chemical-smiles').value = 'Cc1[nH]c2ccccc2c1CCNCc1ccc(/C=C/C(=O)NO)cc1';
      $('#chemical-concentration').value = '0.5 uM';
    }
    renderControlHelp();
    toast('已填入官方示例输入并重置本次导入选择，尚未运行推理。');
  }

  async function lookupChemical() {
    const query = $('#chemical-name').value.trim();
    if (!query) { toast('先填写化合物名称或 PubChem CID。', 'warning'); $('#chemical-name').focus(); return; }
    const button = $('#chemical-lookup');
    button.disabled = true;
    button.innerHTML = '<span class="spinner"></span>';
    try {
      const value = await api('/api/chemical/lookup', { method: 'POST', body: { query }, timeout: 45000 });
      if (!value.smiles) throw new Error('PubChem 未返回 SMILES，请手动填写。');
      // Do not replace a newer user edit with a slow network response.
      if ($('#chemical-name').value.trim() !== query) { toast('查询已完成，但输入已更改，保留当前内容。', 'warning'); return; }
      $('#chemical-smiles').value = value.smiles;
      if (value.name) $('#chemical-name').value = value.name;
      toast(`已从 PubChem 获取化合物${value.cid ? ` · CID ${value.cid}` : ''}`);
    } catch (error) { toast(errorMessage(error), 'error', 10000); }
    finally { button.disabled = false; button.innerHTML = icon('search'); }
  }

  async function importFile(target, input) {
    const file = input.files?.[0];
    if (!file) return;
    if (!/\.(csv|tsv|h5ad)$/i.test(file.name)) { toast('请选择 CSV、TSV 或 H5AD 表达数据文件。', 'warning'); input.value = ''; return; }
    if (file.size <= 0 || file.size > 2 * 1024 ** 3) { toast('导入文件须大于 0 且不超过 2 GiB。', 'warning'); input.value = ''; return; }
    const scale = $('#import-scale').value;
    const targetSum = Number($('#target-sum').value);
    if (scale === 'counts' && (!Number.isFinite(targetSum) || targetSum <= 0)) { toast('请填写大于 0 的每细胞归一化总量。', 'warning'); return; }
    const status = $(`#${target}-status`);
    state.importing.add(target);
    input.disabled = true;
    $('#import-scale').disabled = true;
    $('#target-sum').disabled = true;
    $(`[data-remove="${target}"]`).disabled = true;
    status.className = 'upload-status';
    status.textContent = `正在上传并解析 ${file.name} · ${bytes(file.size)}`;
    renderStatus();
    try {
      const params = new URLSearchParams({ name: file.name, scale, target_sum: String(scale === 'counts' ? targetSum : 10000) });
      const result = await api(`/api/import?${params}`, { method: 'POST', body: file, binary: true, timeout: 0 });
      if (!result.import_id) throw new Error('导入响应缺少记录编号，请重新导入。');
      state.imports[target] = result;
      renderImport(target);
      toast(`${target === 'baseline' ? '对照基线' : '实测扰动数据'}导入完成：${fmt(result.genes_count, 0)} 个基因`);
      if (Array.isArray(result.warnings) && result.warnings.length) toast(result.warnings.join('；'), 'warning', 16000);
    } catch (error) {
      // A failed replacement preserves a previously successful import.
      renderImport(target);
      status.textContent += `；本次导入失败：${errorMessage(error)}`;
      status.classList.add('failed');
      toast(errorMessage(error), 'error', 12000);
    } finally {
      state.importing.delete(target);
      input.disabled = false;
      input.value = '';
      $('#import-scale').disabled = state.importing.size > 0;
      $('#target-sum').disabled = state.importing.size > 0;
      $(`[data-remove="${target}"]`).disabled = false;
      renderControls();
      renderStatus();
    }
  }

  function renderImport(target) {
    const value = state.imports[target];
    const status = $(`#${target}-status`);
    const defaultLabel = target === 'baseline' ? 'CSV / TSV / H5AD' : '用于实测值与预测值对照';
    status.className = `upload-status${value ? ' loaded' : ''}`;
    status.textContent = value ? `${value.name || '表达数据'} · ${fmt(value.genes_count, 0)} 基因 · ${fmt(value.cells_count, 0)} 细胞${value.warnings?.length ? `；${value.warnings.join('；')}` : ''}` : defaultLabel;
    $(`[data-remove="${target}"]`).hidden = !value;
  }

  function inputRequired(id, label) {
    const input = $(id);
    const value = input.value.trim();
    if (!value) { input.focus(); throw new Error(`请填写${label}。`); }
    return value;
  }

  function predictionPayload() {
    const dataset = $('#dataset').value;
    if (!dataset) throw new Error('请先选择可用数据集。');
    const context = state.datasets.find(item => item.id === dataset);
    if (!Number(context?.cell_count) && !state.imports.baseline) {
      $('.import-details').open = true;
      $('#baseline-file').focus();
      throw new Error('此解码器没有可用参考对照，请先导入真实对照 CSV / TSV / H5AD。');
    }
    if (context && kindFor(context) !== state.kind) throw new Error('扰动类型与数据集模板不一致，请重新选择数据集。');
    const perturbation = { kind: state.kind, name: '', smiles: '', concentration: '', genes: [], treatment: '' };
    if (state.kind === 'chemical') {
      perturbation.name = inputRequired('#chemical-name', '化合物名称');
      perturbation.smiles = inputRequired('#chemical-smiles', '化合物 SMILES；也可使用名称右侧的联网查询按钮').replace(/[\r\n]+/g, ' ');
      perturbation.concentration = inputRequired('#chemical-concentration', '浓度及单位，例如 0.5 uM');
      if (!/[A-Za-zµμ]/.test(perturbation.concentration)) { $('#chemical-concentration').focus(); throw new Error('浓度须包含明确单位，例如 0.5 uM 或 10 nM。'); }
    } else if (state.kind === 'genetic' || state.kind === 'cytokine') {
      const genes = inputRequired(state.kind === 'genetic' ? '#genetic-genes' : '#cytokine-name', state.kind === 'genetic' ? '靶基因' : '细胞因子 HGNC 基因符号');
      perturbation.genes = [...new Set(genes.split(/[\s,;，；]+/).map(value => value.trim().toUpperCase()).filter(Boolean))];
      if (!perturbation.genes.length || perturbation.genes.some(gene => !/^[A-Z0-9][A-Z0-9._-]{0,39}$/.test(gene))) throw new Error('请填写有效 HGNC 基因符号，以逗号或换行分隔。');
      perturbation.name = perturbation.genes.join(', ');
    } else {
      perturbation.treatment = inputRequired('#clinical-treatment', '临床条件描述').replace(/[\r\n]+/g, ' ');
      perturbation.name = perturbation.treatment;
    }
    const temperature = Number($('#temperature').value);
    const seed = Number($('#seed').value);
    if ($('#temperature').value === '' || !Number.isFinite(temperature) || temperature < 0 || temperature > 2) throw new Error('温度请输入 0–2 之间的数值。');
    if ($('#seed').value === '' || !Number.isSafeInteger(seed) || seed < 0 || seed > 2147483647) throw new Error('随机种子请输入 0–2147483647 之间的整数。');
    const result = { dataset, control_index: Number($('#control-index').value), perturbation,
      max_new_tokens: Number($('#max-tokens').value), temperature, seed, device: $('#device').value };
    if (state.imports.baseline) result.control_import_id = state.imports.baseline.import_id;
    if (state.imports.observed) result.observed_import_id = state.imports.observed.import_id;
    return result;
  }

  async function startTask(path, body, kind) {
    if (active() || state.requestBusy) { toast('当前任务结束后再发起新的操作。', 'warning'); return false; }
    if (path === '/api/model/download') body = { ...body, source: $('#download-source').value };
    state.requestBusy = true;
    renderStatus();
    try {
      const response = await api(path, { method: 'POST', body });
      if (!response.job_id) throw new Error('任务响应缺少编号，请刷新状态后检查。');
      watchJob(response.job_id, { id: response.job_id, kind, status: 'queued', stage: '任务已提交，等待执行', progress: null });
      return true;
    } catch (error) {
      state.pendingPrediction = null;
      toast(errorMessage(error), 'error', 12000);
      // The server may have accepted a timed-out request; discover its actual state.
      refreshStatus().catch(showConnectionError);
      return false;
    } finally { state.requestBusy = false; renderStatus(); }
  }

  async function runPrediction(event) {
    event.preventDefault();
    if (active() || state.requestBusy || state.importing.size) return;
    if (!state.status?.model?.downloaded) {
      switchView('model');
      $('#download-model').focus();
      toast('先下载模型文件，再返回工作台运行推理。', 'warning');
      return;
    }
    let payload;
    try { payload = predictionPayload(); }
    catch (error) { toast(errorMessage(error), 'warning', 9000); return; }
    const loaded = state.status.model.loaded;
    const currentDevice = String(state.status.model.device || '').toLowerCase();
    if (loaded && payload.device !== 'auto' && !currentDevice.startsWith(payload.device)) {
      toast('所选设备与已加载模型不同。请在“模型与环境”中卸载内存，再加载至新设备。', 'warning', 10000);
      return;
    }
    if (!loaded) {
      state.pendingPrediction = payload;
      const started = await startTask('/api/model/load', { device: payload.device }, 'load');
      if (!started) state.pendingPrediction = null;
    } else await startTask('/api/predict', payload, 'predict');
  }

  function watchJob(id, initial) {
    if (!id) return;
    clearTimeout(state.pollTimer);
    state.activeJob = initial || { id, kind: 'predict', status: 'queued', stage: '读取任务进度', progress: null };
    state.cancelling = false;
    state.pollFailures = 0;
    renderJob();
    renderStatus();
    state.pollTimer = setTimeout(() => pollJob(id), 1000);
  }

  function renderJob() {
    const job = state.activeJob;
    const banner = $('#job-banner');
    if (!job) { banner.hidden = true; return; }
    banner.hidden = false;
    banner.className = `job-banner ${job.status}`;
    const ending = { completed: '完成', failed: '失败', cancelled: '已取消', queued: '等待中', running: '进行中' }[job.status] || job.status;
    setText('#job-title', `${KIND_LABELS[job.kind] || '本地任务'} · ${ending}`);
    setText('#job-stage', job.status === 'failed' ? job.error || '任务失败，请检查模型和运行环境后重试。' : state.cancelling ? '取消请求已发送，等待当前计算步骤结束。' : job.stage || '正在处理');
    const progress = finite(job.progress);
    setText('#job-percent', progress === null || !ACTIVE.has(job.status) ? '' : `${Math.round(Math.max(0, Math.min(1, progress)) * 100)}%`);
    const bar = $('#job-progress');
    bar.classList.toggle('indeterminate', progress === null && ACTIVE.has(job.status));
    bar.style.width = progress === null ? '' : `${Math.max(0, Math.min(1, progress)) * 100}%`;
    $('.progress-track', banner).hidden = !ACTIVE.has(job.status);
    $('.job-symbol', banner).innerHTML = ACTIVE.has(job.status) ? '<span class="spinner"></span>' : icon(job.status === 'completed' ? 'check' : job.status === 'cancelled' ? 'stop' : 'info');
    const cancel = $('#cancel-job');
    cancel.disabled = state.cancelling;
    cancel.innerHTML = ACTIVE.has(job.status) ? `${icon('stop')}${state.cancelling ? '正在取消' : '取消任务'}` : `${icon('close')}收起`;
    cancel.setAttribute('aria-label', ACTIVE.has(job.status) ? '取消当前任务' : '收起任务状态');
  }

  async function pollJob(id) {
    if (state.activeJob?.id !== id || !active()) return;
    try {
      const job = await api(`/api/jobs/${encodeURIComponent(id)}`, { timeout: 20000 });
      if (state.activeJob?.id !== id) return;
      state.activeJob = job;
      state.pollFailures = 0;
      state.connected = true;
      $('#connection-banner').hidden = true;
      renderJob();
      renderStatus();
      if (!ACTIVE.has(job.status)) { await finishJob(job); return; }
    } catch (error) {
      state.pollFailures += 1;
      if (error.status === 404 || error.status === 403) {
        state.pendingPrediction = null;
        state.activeJob = null;
        renderJob();
        showConnectionError(error);
        return;
      }
      setText('#job-stage', `进度读取暂时中断，正在重连。${errorMessage(error)}`);
      if (state.pollFailures === 3) showConnectionError(error);
    }
    if (state.activeJob?.id === id && active()) state.pollTimer = setTimeout(() => pollJob(id), 1000);
  }

  async function finishJob(job) {
    clearTimeout(state.pollTimer);
    state.cancelling = false;
    const pending = state.pendingPrediction;
    state.pendingPrediction = null;
    try { await refreshStatus(); } catch (error) { showConnectionError(error); }
    if (job.status === 'completed') {
      if (job.kind === 'predict') {
        if (job.result_id) {
          try { await openResult(job.result_id, true); toast('推理完成，已载入真实模型输出。'); }
          catch (error) { toast(`任务已完成，读取结果时出错：${errorMessage(error)}`, 'error', 12000); }
          loadHistory(false);
        } else toast('推理任务已完成，但未返回结果编号。请在运行记录中检查。', 'warning', 12000);
      } else if (job.kind === 'load' && pending) {
        await startTask('/api/predict', pending, 'predict');
      } else {
        if (job.kind === 'download') { try { await loadCatalog(); } catch (error) { toast(errorMessage(error), 'error'); } }
        toast(job.kind === 'download' ? '模型文件下载完成，可以加载模型。' : '模型已加载至内存。');
      }
    } else if (job.status === 'failed') toast(job.error || '任务失败，请检查环境后重试。', 'error', 15000);
    else if (job.status === 'cancelled') toast('当前任务已取消，已有结果保留。', 'warning');
    renderStatus();
  }

  async function cancelJob() {
    if (!active()) { state.activeJob = null; renderJob(); return; }
    if (state.cancelling) return;
    state.pendingPrediction = null;
    state.cancelling = true;
    renderJob();
    renderStatus();
    try { await api(`/api/jobs/${encodeURIComponent(state.activeJob.id)}/cancel`, { method: 'POST', body: {} }); }
    catch (error) { state.cancelling = false; toast(errorMessage(error), 'error'); renderJob(); renderStatus(); }
  }

  async function unloadModel() {
    state.requestBusy = true;
    renderStatus();
    try {
      await api('/api/model/unload', { method: 'POST', body: {}, timeout: 120000 });
      await refreshStatus();
      toast('模型已从内存卸载，下载文件保留。');
    } catch (error) { toast(errorMessage(error), 'error'); }
    finally { state.requestBusy = false; renderStatus(); }
  }

  async function openResult(id, navigate = true) {
    const request = ++state.resultRequest;
    const result = await api(`/api/results/${encodeURIComponent(id)}`, { timeout: 120000 });
    if (request !== state.resultRequest) return;
    if (!Array.isArray(result.rows)) throw new Error('结果缺少基因表达行，请检查服务版本。');
    state.result = result;
    state.resultTab = 'difference';
    state.scatterSource = 'control';
    state.tablePage = 0;
    $('#gene-search').value = '';
    $('#result-sort').value = 'abs-delta';
    $('#top-n').value = '20';
    if (navigate) switchView('workspace');
    renderResult();
  }

  function renderResult() {
    const result = state.result;
    if (!result) return;
    $('#result-empty').hidden = true;
    $('#empty-result-label').hidden = true;
    $('#result-content').hidden = false;
    $('#result-actions').hidden = false;
    $('#results-panel')?.classList.add('has-result');
    const rows = result.rows;
    const up = rows.filter(row => finite(row.delta) !== null && Number(row.delta) > 0).length;
    const down = rows.filter(row => finite(row.delta) !== null && Number(row.delta) < 0).length;
    const observed = rows.filter(row => finite(row.observed) !== null).length;
    const meta = result.metadata || {};
    $('#result-summary').innerHTML = `<div class="metric"><strong>${fmt(rows.length, 0)}</strong><span>输出基因</span></div><div class="metric up"><strong>${fmt(up, 0)}</strong><span>表达上调 · Δ &gt; 0</span></div><div class="metric down"><strong>${fmt(down, 0)}</strong><span>表达下调 · Δ &lt; 0</span></div><div class="metric result-provenance"><strong title="${escapeHtml(datasetLabel(meta.dataset))}">${escapeHtml(datasetLabel(meta.dataset))}</strong><span>${observed ? `${fmt(observed, 0)} 个基因含实测值` : '参考对照与预测对比 · 未导入实测值'}</span></div>`;
    const notices = [];
    if (meta.truncated) notices.push('本次生成达到 token 上限且未自然结束，请结合原始输出与运行参数解读结果。');
    if (!rows.length) notices.push('模型返回了结果记录，但没有可展示的基因表达行。请检查原始输出与运行参数。');
    if (Array.isArray(meta.warnings)) notices.push(...meta.warnings.map(displayWarning));
    if (result.metrics?.comparison_comparable === false || meta.comparison_comparable === false) notices.push('当前表达尺度不一致，点图仅展示原始数值分布，不计算相关性或误差统计。');
    else if (result.metrics?.calibration_verified === false || meta.calibration_verified === false) notices.push('当前表达尺度未获校准验证，点图仅作分布查看，暂不计算相关性或误差统计。');
    $('#result-notice').hidden = !notices.length;
    setText('#result-notice', notices.join(' '));
    setText('#raw-output', result.text || '本次记录未包含原始文本。');
    setText('#raw-prompt', result.prompt || '本次记录未包含提示文本。');
    setText('#raw-metadata', JSON.stringify({ id: result.id, created_at: result.created_at, metadata: meta, metrics: result.metrics || {} }, null, 2));
    renderAnalysis();
  }

  function selectRows(rows, search, sort, limit) {
    const needle = search.trim().toLocaleLowerCase();
    const filtered = rows.filter(row => !needle || String(row.gene || '').toLocaleLowerCase().includes(needle));
    const score = (row, key, absolute = false) => {
      const n = finite(row[key]);
      return n === null ? -Infinity : absolute ? Math.abs(n) : n;
    };
    filtered.sort((a, b) => {
      if (sort === 'gene-asc') return String(a.gene || '').localeCompare(String(b.gene || ''), 'en');
      const key = sort === 'predicted-desc' ? 'predicted' : 'delta';
      const absolute = sort === 'abs-delta';
      const left = score(a, key, absolute);
      const right = score(b, key, absolute);
      return left === right ? String(a.gene || '').localeCompare(String(b.gene || ''), 'en') : right - left;
    });
    return { total: filtered.length, rows: limit === 'all' ? filtered : filtered.slice(0, Number(limit)) };
  }

  function renderAnalysis() {
    if (!state.result) return;
    $$('[data-result-tab]').forEach(button => {
      const selected = button.dataset.resultTab === state.resultTab;
      button.classList.toggle('active', selected);
      button.setAttribute('aria-selected', String(selected));
      button.setAttribute('tabindex', selected ? '0' : '-1');
    });
    const selection = selectRows(state.result.rows, $('#gene-search').value, $('#result-sort').value, $('#top-n').value);
    setText('#filtered-count', `${fmt(selection.total, 0)} 个匹配`);
    const tab = state.resultTab;
    $('#table-container').hidden = tab !== 'table';
    $('#chart-container').hidden = tab === 'table';
    if (tab === 'table') renderTable(selection.rows, selection.total);
    else if (tab === 'scatter') renderScatter(selection.rows);
    else renderBars(selection.rows, tab === 'residual' ? 'residual' : 'delta');
    if ($('#export-svg')) $('#export-svg').disabled = tab === 'table' || !$('#chart-container svg');
  }

  function chartWidth() {
    if (typeof document === 'undefined') return 940;
    const container = $('#chart-container');
    if (!container) return 940;
    const style = getComputedStyle(container);
    return Math.max(560, Math.floor(container.clientWidth - parseFloat(style.paddingLeft || '0') - parseFloat(style.paddingRight || '0')));
  }

  function barSVG(rows, key) {
    const width = chartWidth(), left = 145, right = 68, top = 25, rowHeight = 27;
    const height = top + rows.length * rowHeight + 40;
    let maximum = 0;
    rows.forEach(row => { maximum = Math.max(maximum, Math.abs(Number(row[key]))); });
    if (maximum === 0) maximum = 1;
    maximum *= 1.12;
    const plotWidth = width - left - right;
    const center = left + plotWidth / 2;
    const scale = (plotWidth / 2) / maximum;
    const axisBottom = top + rows.length * rowHeight;
    let content = '';
    [-1, -.5, 0, .5, 1].forEach(tick => {
      const x = center + tick * plotWidth / 2;
      content += `<line x1="${x}" y1="${top - 10}" x2="${x}" y2="${axisBottom}" stroke="${tick === 0 ? 'var(--chart-axis)' : 'var(--chart-grid)'}" ${tick === 0 ? '' : 'stroke-dasharray="3 4"'}/><text x="${x}" y="${axisBottom + 23}" text-anchor="middle" fill="var(--chart-muted)" font-size="12">${escapeHtml(fmt(tick * maximum, 2))}</text>`;
    });
    rows.forEach((row, index) => {
      const value = Number(row[key]);
      const y = top + index * rowHeight;
      const length = Math.abs(value) * scale;
      const x = value >= 0 ? center : center - length;
      const color = value >= 0 ? 'var(--chart-up)' : 'var(--chart-down)';
      const fullGene = String(row.gene || '未标注');
      const shortGene = fullGene.length > 16 ? `${fullGene.slice(0, 14)}…` : fullGene;
      const inside = value < 0 && x - left < 54;
      const valueX = value >= 0 ? x + length + 6 : inside ? x + 7 : x - 6;
      const valueAnchor = value >= 0 || inside ? 'start' : 'end';
      const valueColor = inside ? 'var(--chart-on-bar, #ffffff)' : 'var(--chart-muted)';
      content += `<g><title>${escapeHtml(fullGene)} · ${key === 'delta' ? '表达变化 Δ' : '模型残差'}: ${escapeHtml(fmt(value, 6))}</title><text x="${left - 14}" y="${y + 14}" text-anchor="end" fill="var(--chart-text)" font-size="12" font-family="Consolas,monospace">${escapeHtml(shortGene)}</text><rect x="${x}" y="${y + 2}" width="${Math.max(length, .7)}" height="17" rx="2.5" fill="${color}" opacity=".87"/><text x="${valueX}" y="${y + 14}" text-anchor="${valueAnchor}" fill="${valueColor}" font-size="11">${escapeHtml(fmt(value, 3))}</text></g>`;
    });
    return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${key === 'delta' ? '基因表达变化条形图：预测值减对照值' : '模型残差条形图：预测值减全局均值'}" xmlns="http://www.w3.org/2000/svg">${content}</svg>`;
  }

  function chartEmpty(title, note = '') {
    $('#chart-container').innerHTML = `<div class="chart-empty">${icon('chart')}<span>${escapeHtml(title)}</span>${note ? `<small>${escapeHtml(note)}</small>` : ''}</div>`;
  }

  function renderBars(selected, key) {
    const valid = selected.filter(row => finite(row[key]) !== null);
    const rows = valid.slice(0, 200);
    const residual = key === 'residual';
    $('#chart-context').innerHTML = `<strong>${residual ? '模型残差 · 相对全局均值' : '基因表达变化 · Δ'}</strong><span class="legend"><i></i>${residual ? '正残差' : '表达上调'}</span><span class="legend"><i class="down"></i>${residual ? '负残差' : '表达下调'}</span>`;
    if (!rows.length) chartEmpty(selected.length ? '当前结果未包含可绘制的数值' : '没有匹配的基因', selected.length ? '可以在基因明细或原始输出中检查。' : '调整搜索条件后重试。');
    else $('#chart-container').innerHTML = barSVG(rows, key);
    const formula = residual ? '模型残差 = predicted − mean_global，表示相对该上下文全局均值的偏移，不是实测预测误差。' : '表达变化 Δ = predicted − control；数值来自模型归一化表达空间，不等同于经过统计检验的差异表达或 log₂ fold change。';
    setText('#chart-footnote', `${formula} 展示 ${fmt(rows.length, 0)} 个基因${valid.length > 200 ? '（条形图最多绘制 200 个；全部数值可在基因明细或导出文件查看）' : ''}。`);
  }

  function pearson(points) {
    if (points.length < 2) return null;
    let sx = 0, sy = 0;
    points.forEach(point => { sx += point.x; sy += point.y; });
    const mx = sx / points.length, my = sy / points.length;
    let numerator = 0, dx = 0, dy = 0;
    points.forEach(point => { const x = point.x - mx, y = point.y - my; numerator += x * y; dx += x * x; dy += y * y; });
    const denominator = Math.sqrt(dx * dy);
    return denominator > 0 ? Math.max(-1, Math.min(1, numerator / denominator)) : null;
  }

  function scatterSVG(points, source, comparable = true) {
    const width = chartWidth(), height = 430, left = 74, right = 125, top = 30, bottom = 60;
    const plotWidth = width - left - right, plotHeight = height - top - bottom;
    let min = 0, max = 0;
    points.forEach(point => { min = Math.min(min, point.x, point.y); max = Math.max(max, point.x, point.y); });
    if (min === max) max = min + 1;
    const padding = (max - min) * .05;
    min -= padding; max += padding;
    const xScale = value => left + (value - min) / (max - min) * plotWidth;
    const yScale = value => height - bottom - (value - min) / (max - min) * plotHeight;
    let content = '';
    for (let i = 0; i <= 5; i++) {
      const value = min + (max - min) * i / 5;
      const x = xScale(value), y = yScale(value);
      content += `<path d="M${x} ${top}V${height - bottom}M${left} ${y}H${width - right}" fill="none" stroke="var(--chart-grid)" stroke-dasharray="3 4"/><text x="${x}" y="${height - bottom + 22}" fill="var(--chart-muted)" text-anchor="middle" font-size="12">${escapeHtml(fmt(value, 2))}</text><text x="${left - 11}" y="${y + 4}" fill="var(--chart-muted)" text-anchor="end" font-size="12">${escapeHtml(fmt(value, 2))}</text>`;
    }
    if (comparable) content += `<line x1="${xScale(min)}" y1="${yScale(min)}" x2="${xScale(max)}" y2="${yScale(max)}" stroke="var(--chart-axis)" stroke-width="1" stroke-dasharray="5 4"/><text x="${width - right + 12}" y="${top + 10}" fill="var(--chart-muted)" font-size="12">y = x 参考线</text>`;
    const stride = Math.max(1, Math.ceil(points.length / 2000));
    points.forEach((point, index) => {
      if (index % stride !== 0) return;
      content += `<circle cx="${xScale(point.x)}" cy="${yScale(point.y)}" r="${points.length < 80 ? 3.7 : 2.3}" fill="var(--chart-point)" fill-opacity="${points.length < 200 ? .75 : 'var(--chart-point-opacity, .42)'}" stroke="var(--chart-paper)" stroke-width=".35"><title>${escapeHtml(point.gene)} · ${source === 'observed' ? '实测' : '对照'} ${escapeHtml(fmt(point.x, 5))} · 预测 ${escapeHtml(fmt(point.y, 5))}</title></circle>`;
    });
    content += `<text x="${left + plotWidth / 2}" y="${height - 9}" text-anchor="middle" fill="var(--chart-text)" font-size="11">${source === 'observed' ? '实测表达 · Observed' : '对照表达 · Control'}</text><text transform="translate(19 ${top + plotHeight / 2}) rotate(-90)" text-anchor="middle" fill="var(--chart-text)" font-size="11">预测表达 · Predicted</text>`;
    return { svg: `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${source === 'observed' ? '实测与预测' : '对照与预测'}表达散点图" xmlns="http://www.w3.org/2000/svg">${content}</svg>`, displayed: Math.ceil(points.length / stride) };
  }

  function renderScatter(rows) {
    const hasObserved = state.result.rows.some(row => finite(row.observed) !== null);
    if (!hasObserved) state.scatterSource = 'control';
    const source = state.scatterSource;
    const points = rows.filter(row => finite(row[source]) !== null && finite(row.predicted) !== null).map(row => ({ x: Number(row[source]), y: Number(row.predicted), gene: row.gene }));
    const metrics = state.result.metrics || {}, meta = state.result.metadata || {};
    const scaleMismatch = metrics.comparison_comparable === false || meta.comparison_comparable === false;
    const uncalibrated = metrics.calibration_verified === false || meta.calibration_verified === false;
    const comparable = !scaleMismatch && !uncalibrated;
    const r = comparable ? pearson(points) : null;
    const title = source === 'observed' ? '实测 vs 预测 · Obs vs Pred' : '参考对照 vs 预测 · Control vs Pred';
    const scaleLabel = scaleMismatch ? '尺度不一致' : '尺度未验证';
    $('#chart-context').innerHTML = `<strong>${title}${comparable ? '' : ` · ${scaleLabel}`}</strong><span>${comparable ? `当前基因 Pearson r = ${escapeHtml(fmt(r, 3))}` : '仅显示分布 · 相关性统计已停用'}</span>${hasObserved ? `<label class="sr-only" for="scatter-source">散点图横轴来源</label><select id="scatter-source"><option value="control" ${source === 'control' ? 'selected' : ''}>横轴：对照 Control</option><option value="observed" ${source === 'observed' ? 'selected' : ''}>横轴：实测 Observed</option></select>` : ''}`;
    if (hasObserved) $('#scatter-source').addEventListener('change', event => { state.scatterSource = event.target.value; renderAnalysis(); });
    let displayed = 0;
    if (!points.length) chartEmpty('当前筛选范围没有成对的表达数值', '选择其他基因或切换横轴来源。');
    else { const chart = scatterSVG(points, source, comparable); $('#chart-container').innerHTML = chart.svg; displayed = chart.displayed; }
    const comparisonNote = comparable ? `Pearson r 根据当前选中的 ${fmt(points.length, 0)} 对有效基因计算` : `${scaleLabel}：已停用相关性计算与 y = x 参考线；当前包含 ${fmt(points.length, 0)} 对有效基因`;
    setText('#chart-footnote', `${source === 'observed' ? '横轴为用户导入的实测扰动表达，纵轴为模型预测。请确认实测与模型表达量的归一化口径一致。' : '横轴为参考对照，纵轴为模型预测。这是扰动响应对照图，不是预测准确率验证；上传实测扰动数据后可切换 Obs vs Pred。'} ${comparisonNote}${displayed < points.length ? `；散点等间隔抽样显示 ${fmt(displayed, 0)} 个${comparable ? '，统计量未抽样' : ''}` : ''}。`);
  }

  function renderTable(rows, total) {
    const hasObserved = state.result.rows.some(row => finite(row.observed) !== null);
    const pageSize = 100;
    const pages = Math.max(1, Math.ceil(rows.length / pageSize));
    state.tablePage = Math.min(state.tablePage, pages - 1);
    const start = state.tablePage * pageSize;
    const displayed = rows.slice(start, start + pageSize);
    $('#chart-context').innerHTML = '<strong>全部表达字段 · 与导出文件一致</strong><span>缺失值记为 —</span>';
    const fields = ['control', 'mean_global', 'predicted', 'delta', 'residual', ...(hasObserved ? ['observed'] : [])];
    const labels = { control: '对照 Control', mean_global: '全局均值', predicted: '预测 Predicted', delta: '变化 Δ', residual: '模型残差', observed: '实测 Observed' };
    $('#table-container').innerHTML = `<table class="data-table"><thead><tr><th scope="col">基因 Gene</th>${fields.map(field => `<th scope="col">${labels[field]}</th>`).join('')}</tr></thead><tbody>${displayed.length ? displayed.map(row => `<tr><td class="gene">${escapeHtml(row.gene || '—')}</td>${fields.map(field => `<td${field === 'delta' && finite(row.delta) !== null ? ` class="${Number(row.delta) > 0 ? 'positive' : Number(row.delta) < 0 ? 'negative' : ''}"` : ''}>${escapeHtml(fmt(row[field], 5))}</td>`).join('')}</tr>`).join('') : `<tr><td colspan="${fields.length + 1}">没有匹配的基因</td></tr>`}</tbody></table>`;
    $('#chart-footnote').innerHTML = `<span>当前 ${rows.length ? start + 1 : 0}–${Math.min(start + pageSize, rows.length)} / ${fmt(rows.length, 0)} 行；共 ${fmt(total, 0)} 个匹配。CSV / JSON 导出始终包含本次结果的全部基因，不受筛选影响。</span>${pages > 1 ? `<div class="table-pagination"><button class="button subtle small" id="table-prev" ${state.tablePage === 0 ? 'disabled' : ''}>上一页</button><span>第 ${state.tablePage + 1} / ${pages} 页</span><button class="button subtle small" id="table-next" ${state.tablePage === pages - 1 ? 'disabled' : ''}>下一页</button></div>` : ''}`;
    if (pages > 1) {
      $('#table-prev').addEventListener('click', () => { state.tablePage--; renderAnalysis(); $('#table-container').scrollTop = 0; });
      $('#table-next').addEventListener('click', () => { state.tablePage++; renderAnalysis(); $('#table-container').scrollTop = 0; });
    }
  }

  async function loadHistory(render = true) {
    const request = ++state.historyRequest;
    if (render && !state.history.length) $('#history-content').innerHTML = '<div class="panel-empty">正在读取本地记录…</div>';
    try {
      const data = await api('/api/history');
      if (request !== state.historyRequest) return;
      state.history = Array.isArray(data.runs) ? data.runs : [];
      setText('#history-count', state.history.length);
      $('#history-count').hidden = !state.history.length;
      const latest = $('#open-latest-result');
      if (latest) {
        latest.disabled = !state.history.length;
        latest.title = state.history.length ? '查看已完成的真实运行记录，不会触发新推理' : '尚无已完成的运行记录';
      }
      if (!render && state.view !== 'history') return;
      renderHistory();
    } catch (error) {
      if (request !== state.historyRequest) return;
      if (render) $('#history-content').innerHTML = `<div class="panel-empty"><h3>记录读取失败</h3><p>${escapeHtml(errorMessage(error))}</p></div>`;
    }
  }

  function renderHistory() {
    if (!state.history.length) {
      $('#history-content').innerHTML = '<div class="panel-empty"><h3>还没有已完成的推理</h3><p>首次运行完成后，结果与参数会出现在这里。</p></div>';
      return;
    }
    $('#history-content').innerHTML = `<table class="data-table history-table"><thead><tr><th>运行时间</th><th>数据集</th><th>扰动条件</th><th>基因数</th><th>结果</th></tr></thead><tbody>${state.history.map(run => `<tr><td>${escapeHtml(dateLabel(run.created_at))}<span class="history-description">${escapeHtml(String(run.id).slice(0, 12))}</span></td><td>${escapeHtml(datasetLabel(run.dataset))}</td><td>${escapeHtml(perturbationLabel(run.perturbation))}</td><td>${escapeHtml(fmt(run.genes_count, 0))}</td><td><button class="button subtle small" data-open-result="${escapeHtml(run.id)}">查看结果 ${icon('arrow')}</button></td></tr>`).join('')}</tbody></table>`;
    $$('[data-open-result]').forEach(button => button.addEventListener('click', async () => {
      button.disabled = true;
      try { await openResult(button.dataset.openResult); $('.result-card').scrollIntoView({ behavior: 'smooth', block: 'start' }); }
      catch (error) { toast(errorMessage(error), 'error'); }
      finally { button.disabled = false; }
    }));
  }

  function saveBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  async function exportCSV() {
    const result = state.result;
    if (!result) return;
    const button = $('#export-csv');
    button.disabled = true;
    try {
      const blob = await api(`/api/results/${encodeURIComponent(result.id)}/csv`, { responseType: 'blob', timeout: 120000 });
      saveBlob(blob, `cellgemma-${result.id}.csv`);
    } catch (error) { toast(errorMessage(error), 'error'); }
    finally { button.disabled = false; }
  }

  function exportJSON() {
    if (!state.result) return;
    saveBlob(new Blob([JSON.stringify(state.result, null, 2)], { type: 'application/json;charset=utf-8' }), `cellgemma-${state.result.id}.json`);
  }

  function exportSVG() {
    const original = $('#chart-container svg');
    if (!state.result || !original || state.resultTab === 'table') return;
    const clone = original.cloneNode(true);
    const originals = [original, ...original.querySelectorAll('*')];
    const copies = [clone, ...clone.querySelectorAll('*')];
    originals.forEach((node, index) => {
      const computed = getComputedStyle(node);
      for (const attribute of ['fill', 'stroke', 'fill-opacity']) {
        if ((node.getAttribute(attribute) || '').includes('var(')) copies[index].setAttribute(attribute, computed.getPropertyValue(attribute));
      }
      if (node.tagName.toLowerCase() === 'text') copies[index].setAttribute('font-family', 'Segoe UI, Microsoft YaHei, sans-serif');
    });
    const namespace = 'http://www.w3.org/2000/svg';
    const description = document.createElementNS(namespace, 'desc');
    description.textContent = `${datasetLabel(state.result.metadata?.dataset)} · ${$('#chart-context').textContent}. ${$('#chart-footnote').textContent} Model revision: ${state.result.metadata?.model_revision || 'unrecorded'}.`;
    clone.insertBefore(description, clone.firstChild);
    const backdrop = document.createElementNS(namespace, 'rect');
    backdrop.setAttribute('width', '100%'); backdrop.setAttribute('height', '100%');
    backdrop.setAttribute('fill', getComputedStyle(document.documentElement).getPropertyValue('--chart-paper').trim() || '#ffffff');
    clone.insertBefore(backdrop, clone.firstChild);
    const box = original.viewBox.baseVal;
    clone.setAttribute('width', String(box.width)); clone.setAttribute('height', String(box.height));
    clone.setAttribute('xmlns', namespace);
    const xml = new XMLSerializer().serializeToString(clone);
    saveBlob(new Blob(['<?xml version="1.0" encoding="UTF-8"?>\n', xml], { type: 'image/svg+xml;charset=utf-8' }), `cellgemma-${state.result.metadata?.dataset || 'result'}-${state.resultTab}.svg`);
    toast('已导出独立 SVG：保留当前筛选、主题配色与科学标注。');
  }

  async function copyParameters() {
    if (!state.result) return;
    const meta = state.result.metadata || {};
    const text = JSON.stringify({ result_id: state.result.id, dataset: meta.dataset, parameters: meta.parameters,
      perturbation: meta.perturbation, model_revision: meta.model_revision, input_provenance: meta.input_provenance }, null, 2);
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const textarea = document.createElement('textarea');
        textarea.value = text;
        textarea.className = 'clipboard-fallback';
        document.body.append(textarea);
        textarea.select();
        const ok = document.execCommand('copy');
        textarea.remove();
        if (!ok) throw new Error('剪贴板不可用');
      }
      toast('本次结果的真实运行参数已复制。');
    } catch (_) { toast('剪贴板访问失败。可展开“参数与可追溯元数据”手动复制，或导出 JSON。', 'warning', 10000); }
  }

  function bindTabKeyboard(container, selector) {
    container.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key) || !event.target.matches(selector)) return;
      const tabs = $$(selector, container);
      const index = tabs.indexOf(event.target);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
      event.preventDefault();
      tabs[next].focus();
      tabs[next].click();
    });
  }

  function bindEvents() {
    $('#theme-toggle')?.addEventListener('click', () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
    $('#focus-results')?.addEventListener('click', () => focusResults());
    $('#open-latest-result')?.addEventListener('click', openLatestResult);
    $('#export-svg')?.addEventListener('click', exportSVG);
    document.addEventListener('keydown', event => { if (event.key === 'Escape' && document.body.classList.contains('results-focused')) focusResults(false); });
    let resizeTimer;
    window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { if (state.result) renderAnalysis(); }, 150); });
    $$('[data-view]').forEach(button => button.addEventListener('click', event => { event.preventDefault(); switchView(button.dataset.view); }));
    $$('.context-tab').forEach(button => button.addEventListener('click', () => setGroup(button.dataset.group)));
    $$('[data-kind]').forEach(button => button.addEventListener('click', () => setPerturbation(button.dataset.kind)));
    $('#dataset').addEventListener('change', renderControls);
    $('#control-index').addEventListener('change', renderControlHelp);
    $('#fill-example').addEventListener('click', fillOfficialExample);
    $('#chemical-lookup').addEventListener('click', lookupChemical);
    $('#prediction-form').addEventListener('submit', runPrediction);
    $('#cancel-job').addEventListener('click', cancelJob);
    $('#download-model').addEventListener('click', () => startTask('/api/model/download', { source: $('#download-source').value }, 'download'));
    $('#load-model').addEventListener('click', () => startTask('/api/model/load', { device: $('#model-device-select').value }, 'load'));
    $('#unload-model').addEventListener('click', unloadModel);
    $('#device').addEventListener('change', () => { $('#model-device-select').value = $('#device').value; });
    $('#model-device-select').addEventListener('change', () => { $('#device').value = $('#model-device-select').value; });
    $('#refresh-status').addEventListener('click', async event => {
      event.currentTarget.disabled = true;
      try { await refreshStatus(); toast('模型与环境状态已刷新。'); }
      catch (error) { showConnectionError(error); }
      finally { $('#refresh-status').disabled = false; }
    });
    $('#refresh-history').addEventListener('click', () => loadHistory());
    $$('[data-import]').forEach(input => input.addEventListener('change', () => importFile(input.dataset.import, input)));
    $$('[data-remove]').forEach(button => button.addEventListener('click', () => {
      state.imports[button.dataset.remove] = null;
      renderImport(button.dataset.remove);
      renderControls();
    }));
    $('#import-scale').addEventListener('change', () => { $$('.counts-option').forEach(el => { el.hidden = $('#import-scale').value !== 'counts'; }); });
    ['#max-tokens', '#temperature'].forEach(id => $(id).addEventListener('input', () => { setText('#parameter-summary', `${fmt($('#max-tokens').value, 0)} tokens · T ${$('#temperature').value || '—'}`); }));
    $$('[data-result-tab]').forEach(button => button.addEventListener('click', () => { state.resultTab = button.dataset.resultTab; renderAnalysis(); }));
    let searchTimer;
    $('#gene-search').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { state.tablePage = 0; renderAnalysis(); }, 140); });
    ['#result-sort', '#top-n'].forEach(id => $(id).addEventListener('change', () => { state.tablePage = 0; renderAnalysis(); }));
    $('#export-csv').addEventListener('click', exportCSV);
    $('#export-json').addEventListener('click', exportJSON);
    $('#copy-parameters').addEventListener('click', copyParameters);
    bindTabKeyboard($('.context-tabs'), '.context-tab');
    bindTabKeyboard($('.segmented'), '[data-kind]');
    bindTabKeyboard($('.result-tabs'), '[data-result-tab]');
  }

  async function reconnect() {
    const outcome = await Promise.allSettled([refreshStatus(), loadCatalog()]);
    const failure = outcome.find(item => item.status === 'rejected');
    if (failure) showConnectionError(failure.reason);
    else loadHistory(false);
  }

  function initialize() {
    setTheme(document.documentElement.dataset.theme || 'dark', false);
    state.token = readSessionToken();
    bindEvents();
    setPerturbation('chemical');
    reconnect();
    // Job progress uses a separate one-second loop without overlapping requests.
    setInterval(() => {
      if (state.token && !active() && !document.hidden) refreshStatus().catch(showConnectionError);
    }, 15000);
  }

  // Pure functions can be verified with Node; no data fixtures enter the application.
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { escapeHtml, finite, fmt, displayWarning, bytes, groupFor, selectRows, pearson, barSVG, scatterSVG };
  } else initialize();
})();
