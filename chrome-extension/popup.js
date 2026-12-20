const button = document.querySelector("button");
const panel = document.querySelector("section");

function show(status, result = {}) {
    panel.dataset.state = result.ok == null ? "" : result.ok ? "ok" : "error";
    document.querySelector("#status").textContent = status;
    document.querySelector("#title").textContent = result.title || "";
    document.querySelector("#detail").textContent = result.detail || "";
    document.querySelector("#meta").textContent = [
        result.time && new Date(result.time).toLocaleTimeString("zh-CN"), result.cleanup
    ].filter(Boolean).join(" · ");
}

async function request(action) {
    button.disabled = true;
    show(action === "test" ? "正在后台读取商城…" : "正在检查状态…");
    try {
        const result = await chrome.runtime.sendMessage({action});
        if (result === null) show("尚未测试");
        else show(result.ok ? "后台读取成功" : "测试未完成", result);
    } catch {
        show("扩展连接中断", {ok: false, detail: "请重新打开扩展后重试。"});
    } finally {
        button.disabled = false;
    }
}

button.addEventListener("click", () => request("test"));
request("status");
