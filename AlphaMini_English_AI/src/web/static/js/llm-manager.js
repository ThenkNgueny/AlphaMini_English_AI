(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let busy = false, lastProvider = "local";
  async function api(path, body) {
    const response = await fetch("/api/llm/" + path, body === undefined
      ? {cache: "no-store", credentials: "same-origin"}
      : {method: "POST", credentials: "same-origin",
         headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    let value = {};
    try { value = await response.json(); } catch (_) {}
    if (!response.ok) throw new Error(
      typeof value.detail === "string" ? value.detail : ("HTTP " + response.status));
    return value;
  }
  function options(el, models, selected, shared = false) {
    el.replaceChildren();
    if (shared) el.add(new Option("Dùng chung model Chat", ""));
    for (const item of models) el.add(new Option(item.name, item.name));
    if (selected && !models.some(item => item.name === selected)) {
      const option = new Option(selected + " (không có trong Ollama)", selected);
      option.disabled = true;
      el.add(option);
    }
    el.value = selected || "";
  }
  function changeProvider() {
    const compatible = $("cloudProvider").value === "compatible";
    $("cloudBaseRow").hidden = !compatible;
    $("cloudBaseUrl").required = compatible;
  }
  function cloudBody() {
    return {
      provider: $("cloudProvider").value,
      model: $("cloudModel").value.trim(),
      robot_model: $("cloudRobotModel").value.trim(),
      base_url: $("cloudBaseUrl").value.trim(),
      api_key: $("cloudKey").value
    };
  }
  function setBusy(value) {
    busy = value;
    for (const id of ["cloudTest", "cloudApply", "cloudDisable", "cloudRemove"]) {
      $(id).disabled = value;
    }
    if (value) $("llmSave").disabled = true;
  }
  async function refresh() {
    const data = await api("status");
    const cloud = data.cloud || {};
    lastProvider = cloud.active ? cloud.provider : "local";
    $("llmStatus").textContent = cloud.active
      ? ("Cloud AI: " + cloud.provider + " · " + cloud.model + " · " +
         (cloud.key_configured ? "API key đã cấu hình" : "thiếu API key"))
      : (data.connected
         ? ((data.inference_node === "susu" ? "Susu (LAN): " : "Ollama local: ") + data.settings.default_model + " · đang hoạt động")
         : (data.error || "Ollama chưa sẵn sàng, có thể dùng Cloud API"));
    $("llmEndpoint").textContent = cloud.active
      ? (cloud.base_url || "Endpoint bảo mật của nhà cung cấp")
      : data.endpoint;
    if (cloud.active) {
      $("cloudProvider").value = cloud.provider;
      $("cloudModel").value = cloud.model || "";
      $("cloudRobotModel").value = cloud.robot_model || "";
      $("cloudBaseUrl").value = cloud.base_url || "";
    }
    $("cloudKey").value = ""; // Never echo or cache a saved credential.
    $("cloudKeyState").textContent = cloud.active && cloud.key_configured
      ? "API key đã lưu bằng Windows DPAPI; để trống khi kiểm tra lại cùng nhà cung cấp."
      : "Chưa bật Cloud AI. Key chỉ được lưu dạng mã hóa trên máy Windows này.";
    changeProvider();
    $("cloudDisable").disabled = !cloud.active;
    $("llmSpeech").value = data.settings?.speech_mode || "hybrid";
    const localModels = cloud.active ? [] : (data.models || []);
    options($("llmModel"), localModels, cloud.active ? "" : data.settings.default_model);
    options($("llmRobot"), localModels, cloud.active ? "" : data.settings.robot_model, true);
    $("llmSave").disabled = cloud.active || !localModels.length;
  }
  async function performCloud(path, message) {
    if (busy) return;
    setBusy(true);
    $("cloudMessage").textContent = message;
    try {
      const response = await api(path, cloudBody());
      $("cloudMessage").textContent = response.connected
        ? "Kết nối thành công; cấu hình đang dùng vẫn chưa đổi."
        : "Đã xác minh và kích hoạt Cloud AI cho Chat và Robot.";
      if (path.endsWith("activate")) await refresh();
    } catch (error) {
      $("cloudMessage").textContent = error.message;
    } finally { setBusy(false); }
  }
  $("cloudProvider").addEventListener("change", changeProvider);
  $("cloudTest").addEventListener("click", () => performCloud("cloud/test", "Đang kiểm tra API và JSON..."));
  $("cloudForm").addEventListener("submit", (event) => {
    event.preventDefault();
    performCloud("cloud/activate", "Đang kiểm tra model trước khi lưu API key...");
  });
  $("cloudDisable").addEventListener("click", async () => {
    if (busy) return;
    setBusy(true);
    try {
      await api("cloud/disable", {});
      $("cloudMessage").textContent = "Đã trở về Ollama local; khóa Cloud vẫn được mã hóa cho lần sau.";
      await refresh();
    } catch (error) { $("cloudMessage").textContent = error.message; }
    finally { setBusy(false); }
  });
  $("cloudRemove").addEventListener("click", async () => {
    if (busy) return;
    const ok = window.amConfirm ? await window.amConfirm("Xóa API key đã lưu trên máy này và tắt Cloud AI?", "Xóa API key?", "Xóa") : window.confirm("Xóa API key đã lưu trên máy này và tắt Cloud AI?"); if (!ok) return;
    setBusy(true);
    try {
      await api("cloud/remove", {});
      $("cloudMessage").textContent = "Đã xóa cấu hình và khóa Cloud trên máy.";
      await refresh();
    } catch (error) { $("cloudMessage").textContent = error.message; }
    finally { setBusy(false); }
  });
  $("llmRefresh").addEventListener("click", () => {
    if (!busy) refresh().catch(error => $("llmMessage").textContent = error.message);
  });
  $("llmForm").addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    $("llmMessage").textContent = "Đang kiểm tra Ollama...";
    try {
      await api("settings", {
        default_model: $("llmModel").value,
        robot_model: $("llmRobot").value || null,
        speech_mode: $("llmSpeech").value
      });
      $("llmMessage").textContent = "Model Ollama được kiểm tra và áp dụng.";
      await refresh();
    } catch (error) { $("llmMessage").textContent = error.message; }
    finally { setBusy(false); }
  });
  refresh().catch(error => $("llmMessage").textContent = error.message);
})();