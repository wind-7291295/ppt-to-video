<template>
  <el-upload
    drag
    :accept="accept"
    :auto-upload="false"
    :show-file-list="false"
    :on-change="handleChange"
    class="upload-zone"
  >
    <div class="zone-inner">
      <div class="icon">📄</div>
      <div class="text">{{ modelValue ? `已选择：${fileName}` : placeholder }}</div>
      <div class="sub">{{ sizeLimit }} 以内</div>
    </div>
  </el-upload>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'

const props = defineProps({
  modelValue: { type: String, default: '' }, // 落盘路径（上传成功后回写）
  placeholder: { type: String, default: '点击或拖拽文件到此处上传' },
  accept: { type: String, default: '.ppt,.pptx,.png,.jpg,.jpeg,.webp' },
  sizeLimit: { type: String, default: '≤ 200MB' },
})
const emit = defineEmits(['update:modelValue'])
const fileName = ref('')

async function handleChange(file) {
  try {
    const { data } = await api.upload(file.raw)
    fileName.value = data.data.name
    emit('update:modelValue', data.data.path)
    ElMessage.success(`上传成功：${data.data.name}`)
  } catch (e) {
    ElMessage.error(e.message || '上传失败')
  }
}
</script>

<style scoped>
.upload-zone { width: 100%; }
.zone-inner { padding: 10px 0; }
.icon { font-size: 26px; }
.text { font-size: 14px; color: #606266; margin-top: 6px; }
.sub { font-size: 12px; color: #c0c4cc; margin-top: 4px; }
</style>
