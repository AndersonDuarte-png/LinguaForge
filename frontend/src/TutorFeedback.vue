<script setup>
defineProps({
  response: { type: Object, required: true },
  replyEnabled: { type: Boolean, required: true },
})
</script>

<template>
  <section class="tutor-section">
    <h2 lang="pt-BR">Frase correta</h2>
    <p>{{ response.corrected_text }}</p>
  </section>
  <section class="tutor-section" lang="pt-BR">
    <h2>O que foi corrigido</h2>
    <p>{{ response.explanation_pt }}</p>
  </section>
  <section v-if="response.meaning_pt" class="tutor-section" lang="pt-BR">
    <h2>Sentido</h2>
    <p>{{ response.meaning_pt }}</p>
  </section>
  <section v-if="replyEnabled && response.reply_en" class="tutor-section">
    <h2>Reply</h2>
    <p>{{ response.reply_en }}</p>
  </section>
</template>
