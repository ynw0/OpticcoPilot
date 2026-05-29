# OpticCopilot WebUI 紧急修复

## 问题诊断

1. **CSS 冲突**: chat.html 嵌入 489 行 CSS，用 `!important` 覆盖全局 `.workspace` — 导致跨页面渲染错乱
2. **Chat 无反应**: 需验证 SSE `/api/chat/stream` 是否正常工作
3. **Design 页面**: 假数据表 + 按钮无功能 + 缺玻璃库/非球面选项 + 传感器太简陋
4. **Homepage**: 缺 Zemax 交互扩展连接按钮
5. **Viewer**: 缺 Windows 文件选择器
6. **Report**: 有不需要的历史记录
7. **Projects**: 用户质疑必要性

## TODOs

- [ ] 1. 修复 Chat SSE — 验证 `/api/chat/stream` 服务端是否正常，修复 PlannerAgent/ZemaxOperatorAgent 错误处理
- [ ] 2. 清理 CSS 冲突 — 将 chat.html 内嵌 CSS 移到 style.css，去掉 `!important` 覆盖
- [ ] 3. 重做 Homepage — 加 Zemax 连接按钮（交互扩展模式流程），去假光学参数
- [ ] 4. 重做 Design 页 — 去假数据表，加玻璃库选择，加非球面选项，传感器自定义，按钮接真实功能
- [ ] 5. 重做 Viewer 页 — 加 Windows 文件选择器（`<input type="file">` 选 .zmx），真实数据
- [ ] 6. 重做 Report 页 — 去历史记录，真实数据
- [ ] 7. 移除 Projects 模块
- [ ] 8. 构建、部署到 C:\test、启动、验证
