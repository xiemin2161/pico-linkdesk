'use strict';
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('linkDeskCast', {
  action: value => ipcRenderer.send('linkdesk-cast-action', value),
  observe: listener => ipcRenderer.on('linkdesk-cast-state', (_, value) => listener(value))
});
