const $ = (id) => document.getElementById(id);

const els = {
  btnRefresh: $('btnRefresh'),
  videosList: $('videosList'),
  videosEmpty: $('videosEmpty'),
  videosCount: $('videosCount'),
  uploadForm: $('uploadForm'),
  uploadFile: $('uploadFile'),
  uploadMax: $('uploadMax'),
  btnUpload: $('btnUpload'),
  deploySelect: $('deploySelect'),
  deployCodec: $('deployCodec'),
  btnDeploy: $('btnDeploy'),
  deployResult: $('deployResult'),
  streamsList: $('streamsList'),
  streamsEmpty: $('streamsEmpty'),
  streamsCount: $('streamsCount'),
  toast: $('toast'),
};

function showToast(title, message) {
  els.toast.hidden = false;
  els.toast.innerHTML = `<div class="t">${escapeHtml(title)}</div><div class="m">${escapeHtml(message)}</div>`;
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => {
    els.toast.hidden = true;
  }, 4000);
}

// Default to 5GB until the server reports the actual configured limit.
let maxUploadBytes = 5 * 1024 * 1024 * 1024;

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return '—';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  let n = bytes;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  const rounded = n >= 100 || Number.isInteger(n) ? Math.round(n) : Math.round(n * 10) / 10;
  return `${rounded} ${units[i]}`;
}

function escapeHtml(s) {
  return String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

async function api(path, options) {
  const res = await fetch(path, options);
  const text = await res.text();
  let body;
  try { body = text ? JSON.parse(text) : null; } catch { body = text; }
  if (!res.ok) {
    const detail = body && typeof body === 'object' ? (body.detail || JSON.stringify(body)) : String(body);
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return body;
}

function renderVideos(videos) {
  els.videosList.innerHTML = '';
  els.deploySelect.innerHTML = '';

  els.videosCount.textContent = `${videos.length} video${videos.length === 1 ? '' : 's'}`;

  if (!videos.length) {
    els.videosEmpty.hidden = false;
    els.btnDeploy.disabled = true;
    els.deploySelect.disabled = true;
    els.deploySelect.innerHTML = '<option value="">No videos</option>';
    return;
  }

  els.videosEmpty.hidden = true;
  els.deploySelect.disabled = false;

  for (const v of videos) {
    const row = document.createElement('div');
    row.className = 'item';
    row.innerHTML = `<div><div class="name">${escapeHtml(v)}</div><div class="meta">MP4</div></div>`;
    const btnGroup = document.createElement('div');
    btnGroup.className = 'row';

    const btn = document.createElement('button');
    btn.className = 'btn btn-ghost';
    btn.setAttribute('data-deploy-for', v);
    btn.textContent = 'Deploy';
    btn.addEventListener('click', () => deploy(v));
    btnGroup.appendChild(btn);

    const del = document.createElement('button');
    del.className = 'btn btn-danger';
    del.textContent = 'Delete';
    del.title = `Delete ${v}`;
    del.addEventListener('click', () => deleteVideo(v));
    btnGroup.appendChild(del);

    row.appendChild(btnGroup);
    els.videosList.appendChild(row);

    const opt = document.createElement('option');
    opt.value = v;
    opt.textContent = v;
    els.deploySelect.appendChild(opt);
  }

  els.btnDeploy.disabled = false;
}

function statusDot(status) {
  const s = (status || '').toLowerCase();
  if (s === 'running') return 'ok';
  if (s === 'exited' || s === 'dead') return 'bad';
  return '';
}

function renderStreams(streams) {
  els.streamsList.innerHTML = '';
  els.streamsCount.textContent = `${streams.length} stream${streams.length === 1 ? '' : 's'}`;

  if (!streams.length) {
    els.streamsEmpty.hidden = false;
    return;
  }
  els.streamsEmpty.hidden = true;

  for (const s of streams) {
    const el = document.createElement('div');
    el.className = 'stream';

    const left = document.createElement('div');
    left.className = 'left';
    const codecLabel = s.codec ? s.codec : '—';
    left.innerHTML = `
      <div class="row" style="justify-content:space-between">
        <div>
          <div style="font-weight:600">${escapeHtml(s.stream_name)}</div>
          <div class="pill"><span class="dot ${statusDot(s.status)}"></span>${escapeHtml(s.status || 'unknown')} • port ${escapeHtml(s.port)} • <span class="label">codec</span> ${escapeHtml(codecLabel)}</div>
        </div>
      </div>
      <div class="muted">${escapeHtml(s.container_name || '')}</div>
    `;

    const right = document.createElement('div');
    right.className = 'right';
    right.innerHTML = `
      <div><span class="label">RTSP</span> <a href="#" data-copy="${escapeHtml(s.rtsp_url)}">${escapeHtml(s.rtsp_url)}</a></div>
    `;

    const stop = document.createElement('button');
    stop.className = 'btn btn-danger';
    stop.textContent = 'Stop';
    stop.title = `Stop this stream (port ${s.port})`;
    stop.addEventListener('click', () => stopStream(s.port, s.stream_name));

    el.appendChild(left);
    el.appendChild(right);
    el.appendChild(stop);

    el.addEventListener('click', async (e) => {
      const a = e.target.closest('a[data-copy]');
      if (!a) return;
      e.preventDefault();
      const val = a.getAttribute('data-copy');
      try {
        await navigator.clipboard.writeText(val);
        showToast('Copied', val);
      } catch {
        showToast('Copy failed', 'Your browser blocked clipboard access.');
      }
    });

    els.streamsList.appendChild(el);
  }
}

async function refreshAll() {
  try {
    const [v, s] = await Promise.all([
      api('/videos'),
      api('/rtsp/streams'),
    ]);
    if (Number.isFinite(v.max_upload_bytes) && v.max_upload_bytes > 0) {
      maxUploadBytes = v.max_upload_bytes;
    }
    if (els.uploadMax) els.uploadMax.textContent = formatBytes(maxUploadBytes);
    renderVideos(v.videos || []);
    renderStreams(s.streams || []);
  } catch (e) {
    showToast('Refresh failed', e.message || String(e));
  }
}

async function upload(file) {
  const fd = new FormData();
  fd.append('file', file);
  els.btnUpload.disabled = true;
  try {
    const r = await api('/videos/upload', { method: 'POST', body: fd });
    showToast('Upload complete', `${r.filename} (${r.bytes} bytes)`);
    els.uploadFile.value = '';
    els.btnUpload.disabled = true;
    await refreshAll();
  } catch (e) {
    showToast('Upload failed', e.message || String(e));
    els.btnUpload.disabled = false;
  }
}

function setDeployLoading(isLoading, filename) {
  const hasFilename = !!filename;

  // Main deploy button
  if (isLoading) {
    els.btnDeploy.classList.add('is-loading');
    els.btnDeploy.disabled = true;
  } else {
    els.btnDeploy.classList.remove('is-loading');
    // Re-enable main button only when a video is selectable
    els.btnDeploy.disabled = !els.deploySelect.value;
  }

  // Inline deploy buttons
  const inlineButtons = document.querySelectorAll('[data-deploy-for]');
  inlineButtons.forEach((btn) => {
    const match = hasFilename && btn.getAttribute('data-deploy-for') === filename;
    if (isLoading) {
      btn.disabled = true;
      if (match) btn.classList.add('is-loading');
    } else {
      btn.disabled = false;
      btn.classList.remove('is-loading');
    }
  });

  // Deploy result area
  if (isLoading && hasFilename) {
    els.deployResult.hidden = false;
    els.deployResult.classList.add('is-loading');
    els.deployResult.textContent = `Deploying ${filename}\u2026`;
  } else {
    els.deployResult.classList.remove('is-loading');
  }
}

async function deploy(filename) {
  if (!filename) return;
  const codec = (els.deployCodec && els.deployCodec.value) ? els.deployCodec.value : 'copy';
  setDeployLoading(true, filename);
  try {
    const r = await api(`/rtsp/deploy/${encodeURIComponent(filename)}?codec=${encodeURIComponent(codec)}`, { method: 'POST' });
    els.deployResult.hidden = false;
    els.deployResult.classList.remove('is-loading');
    els.deployResult.innerHTML = `Deployed <b>${escapeHtml(filename)}</b> \u2192 <span class="muted">${escapeHtml(r.rtsp_url)}</span>`;
    showToast('Deployed', r.rtsp_url);
    await refreshAll();
  } catch (e) {
    showToast('Deploy failed', e.message || String(e));
  } finally {
    setDeployLoading(false, filename);
  }
}

async function stopStream(port, streamName) {
  if (port == null) return;
  if (!confirm(`Stop stream "${streamName}" on port ${port}?`)) return;
  try {
    await api(`/rtsp/stream/${port}`, { method: 'DELETE' });
    showToast('Stopped', `Stream on port ${port}`);
    await refreshAll();
  } catch (e) {
    showToast('Stop failed', e.message || String(e));
  }
}

async function deleteVideo(filename) {
  if (!filename) return;
  if (!confirm(`Delete video "${filename}"? This cannot be undone.`)) return;
  try {
    await api(`/videos/${encodeURIComponent(filename)}`, { method: 'DELETE' });
    showToast('Deleted', filename);
    await refreshAll();
  } catch (e) {
    showToast('Delete failed', e.message || String(e));
  }
}

function validateUploadSelection() {
  const f = els.uploadFile.files && els.uploadFile.files[0];
  if (!f) {
    els.btnUpload.disabled = true;
    return;
  }
  const name = (f.name || '').toLowerCase();
  if (!name.endsWith('.mp4')) {
    els.btnUpload.disabled = true;
    showToast('Invalid file', 'Please choose an .mp4 file.');
    return;
  }
  if (f.size > maxUploadBytes) {
    els.btnUpload.disabled = true;
    showToast('File too large', `Maximum size is ${formatBytes(maxUploadBytes)} (selected ${formatBytes(f.size)}).`);
    return;
  }
  els.btnUpload.disabled = false;
}

els.btnRefresh.addEventListener('click', refreshAll);
els.uploadFile.addEventListener('change', validateUploadSelection);

els.uploadForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = els.uploadFile.files && els.uploadFile.files[0];
  if (!f) return;
  if (!String(f.name || '').toLowerCase().endsWith('.mp4')) {
    showToast('Invalid file', 'Please choose an .mp4 file.');
    return;
  }
  if (f.size > maxUploadBytes) {
    showToast('File too large', `Maximum size is ${formatBytes(maxUploadBytes)} (selected ${formatBytes(f.size)}).`);
    return;
  }
  await upload(f);
});

els.btnDeploy.addEventListener('click', () => deploy(els.deploySelect.value));

refreshAll();
