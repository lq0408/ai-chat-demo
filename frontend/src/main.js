import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'

const app = createApp(App)
app.use(ElementPlus)        // 注册 Element Plus 组件库
app.use(router)             // 注册 Vue Router 路由
app.mount('#app')           // 挂载到 index.html 的 #app 元素