import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createServer } from 'vite'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

let vite
let TutorFeedback

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false } })
  TutorFeedback = (await vite.ssrLoadModule('/src/TutorFeedback.vue')).default
})

after(async () => {
  await vite?.close()
})

const response = {
  corrected_text: 'I saw her duck.',
  explanation_pt: 'A frase está gramaticalmente correta.',
  meaning_pt: 'Você viu o pato dela ou viu a pessoa se abaixar?',
  reply_en: 'Where were you?',
}

function headings(html) {
  return [...html.matchAll(/<h2[^>]*>([^<]*)<\/h2>/g)].map((match) => match[1])
}

test('shows corrected text, explanation and clarification with Reply disabled', async () => {
  const html = await renderToString(createSSRApp(TutorFeedback, { response, replyEnabled: false }))

  assert.deepEqual(headings(html), ['Frase correta', 'O que foi corrigido', 'Sentido'])
  assert.ok(html.includes(response.meaning_pt))
  assert.ok(!html.includes(response.reply_en))
})

test('shows optional Reply and still renders messages saved before Sentido existed', async () => {
  const legacyResponse = {
    corrected_text: response.corrected_text,
    explanation_pt: response.explanation_pt,
    reply_en: response.reply_en,
  }
  const html = await renderToString(createSSRApp(TutorFeedback, {
    response: legacyResponse,
    replyEnabled: true,
  }))

  assert.deepEqual(headings(html), ['Frase correta', 'O que foi corrigido', 'Reply'])
  assert.ok(html.includes(response.reply_en))
})
