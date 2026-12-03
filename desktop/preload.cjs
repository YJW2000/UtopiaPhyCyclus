const { contextBridge, ipcRenderer, webFrame } = require('electron');

const titlebarHeightArg = process.argv.find(arg => arg.startsWith('--utopia-titlebar-height='));
if (titlebarHeightArg) {
  // Electron sizes the native caption buttons in DIP, even when the page is zoomed.
  const heightDip = Number(titlebarHeightArg.split('=')[1]);
  const syncTitlebarHeight = () => {
    const cssHeight = Math.ceil(heightDip / webFrame.getZoomFactor());
    document.documentElement.style.setProperty('--utopia-titlebar-height', `${cssHeight}px`);
  };
  window.addEventListener('DOMContentLoaded', syncTitlebarHeight, { once: true });
  window.addEventListener('resize', syncTitlebarHeight);
}

contextBridge.exposeInMainWorld('utopia', {
  call: (method, params) => ipcRenderer.invoke('utopia:call', method, params),
  openFile: kind => ipcRenderer.invoke('utopia:open-file', kind),
  readClipboardImage: () => ipcRenderer.invoke('utopia:read-clipboard-image'),
  saveFile: (kind, suggestedName) => ipcRenderer.invoke('utopia:save-file', kind, suggestedName),
  chooseLibrary: () => ipcRenderer.invoke('utopia:choose-library'),
  asset: path => ipcRenderer.invoke('utopia:asset', path),
  detectEnvironment: () => ipcRenderer.invoke('utopia:detect-environment'),
  installEnvironmentTool: id => ipcRenderer.invoke('utopia:install-environment-tool', id),
  openEnvironmentHelp: id => ipcRenderer.invoke('utopia:open-environment-help', id),
  checkUpdate: startup => ipcRenderer.invoke('utopia:check-update', startup),
  downloadUpdate: () => ipcRenderer.invoke('utopia:download-update'),
  restartForUpdate: () => ipcRenderer.invoke('utopia:restart-for-update'),
  onUpdateProgress: listener => {
    const receive = (_event, percent) => listener(percent);
    ipcRenderer.on('utopia:update-progress', receive);
    return () => ipcRenderer.off('utopia:update-progress', receive);
  },
  tintWindowControls: color => ipcRenderer.invoke('utopia:tint-window-controls', color),
  papilotTheme: tokens => ipcRenderer.invoke('utopia:papilot-theme', tokens),
  papilotShow: bounds => ipcRenderer.invoke('utopia:papilot-show', bounds),
  papilotBounds: bounds => ipcRenderer.invoke('utopia:papilot-bounds', bounds),
  papilotHide: () => ipcRenderer.invoke('utopia:papilot-hide'),
  papilotModels: () => ipcRenderer.invoke('utopia:papilot-models'),
  papilotQuickNotes: notes => ipcRenderer.invoke('utopia:papilot-quick-notes', notes),
  papilotOpenQuestion: (id, revision, openManuscript) =>
    ipcRenderer.invoke('utopia:papilot-open-question', id, revision, openManuscript),
  onPapilotShortcut: listener => {
    const receive = () => listener();
    ipcRenderer.on('utopia:papilot-shortcut', receive);
    return () => ipcRenderer.off('utopia:papilot-shortcut', receive);
  },
});
