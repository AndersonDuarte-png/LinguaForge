<script setup>
import { computed } from 'vue'

const props = defineProps({
  result: { type: Object, required: true },
  text: { type: String, required: true },
  sourceLanguage: { type: String, required: true },
  targetLanguage: { type: String, required: true },
})

const choice = defineModel({ type: Number, default: null })
const interpretations = computed(() => props.result.interpretations ?? [])
const alternatives = computed(() => props.result.alternatives ?? [])
const translation = computed(() => alternatives.value.length
  ? alternatives.value[choice.value]?.translation
  : props.result.translation)
const sourceLang = computed(() => props.sourceLanguage === 'pt' ? 'pt-BR' : 'en')
const targetLang = computed(() => props.targetLanguage === 'pt' ? 'pt-BR' : 'en')

const sourceSegments = computed(() => {
  // O servidor usa pontos de código Unicode, enquanto os índices de strings JS usam UTF-16.
  const characters = Array.from(props.text)
  const segments = []
  let cursor = 0
  for (const { start, end, kind } of interpretations.value) {
    if (cursor < start) {
      segments.push({ start: cursor, text: characters.slice(cursor, start).join('') })
    }
    segments.push({ start, kind, text: characters.slice(start, end).join('') })
    cursor = end
  }
  if (cursor < characters.length) {
    segments.push({ start: cursor, text: characters.slice(cursor).join('') })
  }
  return segments
})
</script>

<template>
  <div class="translation-result">
    <section v-if="interpretations.length">
      <h2>Original text</h2>
      <p :lang="sourceLang"><template v-for="segment in sourceSegments" :key="segment.start"><mark
        v-if="segment.kind"
        class="translation-mark"
        :class="{ 'translation-mark-context': segment.kind === 'context' }"
      >{{ segment.text }}</mark><template v-else>{{ segment.text }}</template></template></p>
    </section>

    <fieldset v-if="alternatives.length" class="translation-choices" lang="pt-BR">
      <legend>Escolha o sentido</legend>
      <label v-for="(alternative, index) in alternatives" :key="alternative.reading_pt">
        <input v-model="choice" type="radio" name="translation-reading" :value="index">
        <span>{{ alternative.reading_pt }}</span>
      </label>
    </fieldset>

    <section v-if="translation">
      <h2>Translation</h2>
      <p :lang="targetLang">{{ translation }}</p>
    </section>

    <section v-if="interpretations.length || result.interpretation_pt" lang="pt-BR">
      <h2>Como foi interpretado</h2>
      <ul v-if="interpretations.length" class="translation-interpretations">
        <li v-for="item in interpretations" :key="item.start">
          <strong :lang="sourceLang">{{ item.original }} → {{ item.interpreted_as }}</strong>
          <span class="translation-interpretation-kind">{{ item.kind === 'context' ? 'Leitura pelo contexto' : 'Erro de digitação' }}</span>
          <p v-if="item.reason_pt">{{ item.reason_pt }}</p>
        </li>
      </ul>
      <p v-if="result.interpretation_pt">{{ result.interpretation_pt }}</p>
    </section>
  </div>
</template>
