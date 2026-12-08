"use strict";

// Thin wrapper around the RalphMan JSON API exposed by server.py.

const api = {
  async request(method, url, body) {
    const options = { method };
    if (body !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || ("HTTP " + response.status));
    }
    return data;
  },
  listGoals() { return api.request("GET", "/api/goals"); },
  getGoal(name) { return api.request("GET", "/api/goals/" + encodeURIComponent(name)); },
  createGoal(name, content) { return api.request("POST", "/api/goals", { name, content }); },
  saveGoal(name, payload) { return api.request("PUT", "/api/goals/" + encodeURIComponent(name), payload); },
  deleteGoal(name) { return api.request("DELETE", "/api/goals/" + encodeURIComponent(name)); },
  feederStatus() { return api.request("GET", "/api/feeder/status"); },
  feederLog(offset) { return api.request("GET", "/api/feeder/log?offset=" + offset); },
  startFeeder() { return api.request("POST", "/api/feeder/start"); },
  stopFeeder() { return api.request("DELETE", "/api/feeder/stop"); },
  clearFeederLog() { return api.request("DELETE", "/api/feeder/log"); },
  currentLoop() { return api.request("GET", "/api/current-loop"); },
  settings() { return api.request("GET", "/api/settings"); },
  saveSettings(payload) { return api.request("POST", "/api/settings", payload); },
  listChats() { return api.request("GET", "/api/chats"); },
  createChat(title) { return api.request("POST", "/api/chats", { title }); },
  getChat(id) { return api.request("GET", "/api/chats/" + encodeURIComponent(id)); },
  deleteChat(id) { return api.request("DELETE", "/api/chats/" + encodeURIComponent(id)); },
  sendChatMessage(id, text) {
    return api.request("POST", "/api/chats/" + encodeURIComponent(id) + "/messages", { text });
  },
  stopChatTurn(id) {
    return api.request("POST", "/api/chats/" + encodeURIComponent(id) + "/stop", {});
  },
  listRuns() { return api.request("GET", "/api/runs"); },
  getRun(id) { return api.request("GET", "/api/runs/" + encodeURIComponent(id)); },
  getRunIteration(id, iteration) {
    return api.request("GET", "/api/runs/" + encodeURIComponent(id) + "/iterations/" + iteration);
  },
};
