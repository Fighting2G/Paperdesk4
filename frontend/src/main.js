import { createApp } from "vue";
import { createRouter, createWebHashHistory } from "vue-router";
import App from "./App.vue";
import Workspace from "./views/Workspace.vue";
import Tasks from "./views/Tasks.vue";
import History from "./views/History.vue";
import Tools from "./views/Tools.vue";
import Settings from "./views/Settings.vue";
import "./style.css";
import "./appearance.css";

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/", redirect: "/search" },
    { path: "/search", component: Workspace, meta: { title: "文献检索" } },
    { path: "/library", component: Workspace, meta: { title: "我的文献" } },
    { path: "/tasks", component: Tasks, meta: { title: "任务与报告" } },
    { path: "/history", component: History, meta: { title: "检索历史" } },
    { path: "/tools", component: Tools, meta: { title: "实用工具" } },
    { path: "/settings", component: Settings, meta: { title: "模型与数据源" } },
    { path: "/:pathMatch(.*)*", redirect: "/search" },
  ],
});
createApp(App).use(router).mount("#app");
