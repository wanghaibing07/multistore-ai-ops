# Plan 2 提货与制码工作台浏览器验收

此测试打开已经构建的真实前端，API 全部在浏览器内使用合成回包。它只绑定一个临时回环地址，拦截外部请求，不运行真实后端、读取运行数据或联系上游。

在 `plan2_redeem_service/frontend` 目录：

```sh
npm ci --ignore-scripts
npm run typecheck
npm test
npm run build
python -m pip install playwright
python -m playwright install chromium --only-shell
python tests/browser_smoke.py
```

已有兼容无界面 Chromium 时，可设 `PLAN2_SMOKE_CHROMIUM=/path/to/chromium`。可用 `--dist` 对照另一份构建；`--observe-baseline` 会打印旧版的负向观察而不据此失败。`--screenshots <目录>` 保留合成数据演练截图；不要提交截图或测试浏览器缓存。

本验收不代表生产、支付、库存真实数量或上游交付已验证。未授权上线时，只交付本地变更和可重建的前端产物。
