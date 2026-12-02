<template>
  <el-container class="layout">
    <el-header class="header">
      <div class="brand" @click="$router.push('/')">
        <span class="logo">🎬</span>
        <span class="title">PPT → 视频智能 Agent</span>
      </div>
      <nav class="nav">
        <router-link to="/" exact-active-class="active">创建任务</router-link>
        <router-link to="/history" active-class="active">历史任务</router-link>
      </nav>
    </el-header>
    <el-main class="main">
      <router-view />
    </el-main>
  </el-container>
</template>

<script setup>
// 顶层布局（§9.1 页面结构：任务创建 / 进度 / 历史）
</script>

<style scoped>
.layout { min-height: 100vh; }
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: linear-gradient(90deg, #1f2d3d 0%, #2c3e50 100%);
  color: #fff;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
}
.brand { display: flex; align-items: center; cursor: pointer; }
.logo { font-size: 22px; margin-right: 8px; }
.title { font-size: 18px; font-weight: 600; letter-spacing: 1px; }
.nav a {
  color: rgba(255, 255, 255, 0.8);
  text-decoration: none;
  margin-left: 24px;
  padding: 6px 12px;
  border-radius: 6px;
  transition: all 0.2s;
}
.nav a:hover, .nav a.active { background: rgba(255, 255, 255, 0.15); color: #fff; }
.main { background: #f5f7fa; padding: 24px; }
</style>
