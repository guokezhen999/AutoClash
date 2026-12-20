const STORE_URL = "https://store.supercell.com/zh-cn/clashofclans";
const TIMEOUT = 20000;
let running = null;

// Chrome serializes this function into the new tab. Keep it self-contained.
function inspectStore(expectedUrl) {
    if (location.href !== expectedUrl) return null;
    const controls = [...document.querySelectorAll("button, a, [role=button]")]
        .filter(el => el.getClientRects().length)
        .map(el => (el.getAttribute("aria-label") || el.innerText || "").trim());
    const title = document.title.trim();
    if (!title || !title.includes("部落冲突")) return null;
    if (controls.includes("奖励之路")) return {title, detail: "已读到「奖励之路」入口"};
    if (controls.includes("登录")) return {title, detail: "页面显示「登录」，请检查当前个人资料的登录状态"};
    return null;
}

async function testConnection() {
    const tab = await chrome.tabs.create({url: STORE_URL, active: false});
    let takenOver = tab.active;
    const onActivated = info => {
        if (info.tabId === tab.id) takenOver = true;
    };
    chrome.tabs.onActivated.addListener(onActivated);
    let result;
    let cleanup = "测试页已保留";
    try {
        const deadline = Date.now() + TIMEOUT;
        while (Date.now() < deadline) {
            if (takenOver) break;
            const current = await chrome.tabs.get(tab.id);
            if (current.active) {
                takenOver = true;
                break;
            }
            if (current.url === STORE_URL && !current.pendingUrl && current.status === "complete") {
                const [frame] = await chrome.scripting.executeScript({
                    target: {tabId: tab.id},
                    func: inspectStore,
                    args: [STORE_URL],
                });
                if (frame?.result) {
                    result = {ok: true, ...frame.result};
                    break;
                }
            } else if (current.url && current.url !== "about:blank" && current.url !== STORE_URL && !current.pendingUrl) {
                break;
            }
            await new Promise(resolve => setTimeout(resolve, 500));
        }
        result ??= {ok: false, detail: "未识别到商城入口，请检查网络、页面语言和扩展的网站访问权限。"};
    } catch {
        result = {ok: false, detail: "读取中断，请检查测试页是否已关闭或扩展权限是否可用。"};
    } finally {
        try {
            const current = await chrome.tabs.get(tab.id);
            if (!takenOver && !current.active && current.url === STORE_URL && !current.pendingUrl) {
                await chrome.tabs.remove(tab.id);
                cleanup = "测试页已关闭";
            }
        } catch {
            cleanup = "测试页已关闭或无法访问";
        }
        chrome.tabs.onActivated.removeListener(onActivated);
    }
    if (takenOver) return {ok: false, detail: "你已切换到测试页，自动操作已停止。", cleanup};
    return {...result, cleanup};
}

chrome.runtime.onMessage.addListener(({action}, sender, reply) => {
    if (sender.id !== chrome.runtime.id || sender.tab) return;
    if (action === "test" && !running) {
        running = testConnection()
            .catch(() => ({ok: false, detail: "无法创建后台标签页，请在普通 Chrome 窗口中重试。"}))
            .then(async result => {
                const last = {...result, time: Date.now()};
                await chrome.storage.session.set({last});
                return last;
            })
            .finally(() => { running = null; });
    }
    if (action !== "test" && action !== "status") return;
    const response = running || chrome.storage.session.get("last").then(data => data.last || null);
    response.then(reply, () => reply({ok: false, detail: "无法读取测试结果，请重新测试。"}));
    return true;
});
