<template>
  <el-container>
    <!-- 左侧边栏 -->
    <el-aside class="sidebar">
      <div class="logo">AI 应用工程师</div>
      <el-menu :default-active="$route.path" router class="el-menu-vertical-demo">
        <el-menu-item index="/stream">
          <span slot="title">流式对话</span>
        </el-menu-item>
        <el-menu-item index="/extract">
          <span slot="title">结构化输出</span>
        </el-menu-item>
        <el-menu-item index="/business">
          <span slot="title">业务助手</span>
        </el-menu-item>
        <el-menu-item index="/chat">
          <span slot="title">RAG知识库问答</span>
        </el-menu-item>
        <el-menu-item index="/knowledge">
          <span slot="title">知识库管理</span>
        </el-menu-item>
        <el-menu-item index="/analysis">
          <span slot="title">AI 数据分析</span>
        </el-menu-item>
        <el-menu-item index="/agent">
          <span slot="title">多 Agent 工作台</span>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <!-- 右侧主内容 -->
    <el-container>
      <el-header>
        <div class="header-title">企业 AI 知识库</div>
      </el-header>
      <el-main>
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
</script>

<style>
.el-header {
  background-color: #b3a0ff;
  color: #333;
  line-height: 60px;
}
.el-aside {
  background-color: #d3dce6;
  color: #333;
}
.header-title {
  font-size: 20px;
  font-weight: bold;
  margin-left: 20px;
}
.logo {
  height: 60px;
  line-height: 60px;
  text-align: center;
  font-weight: bold;
  color: #333;
  font-size: 18px;
}
</style>