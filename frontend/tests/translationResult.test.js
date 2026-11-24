import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createServer } from 'vite'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

let vite
let TranslationResult

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false } })
  TranslationResult = (await vite.ssrLoadModule('/src/TranslationResult.vue')).default
})

after(async () => {
  await vite?.close()
})

test('preserves the original text and distinguishes typos from context-based readings', async () => {
  const text = '🙂 Presciso renovar o contato. <test>'
  const html = await renderToString(createSSRApp(TranslationResult, {
    text, sourceLanguage: 'pt', targetLanguage: 'en',
    result: {
      translation: 'I need to renew the contract.',
      interpretations: [
        { start: 2, end: 10, original: 'Presciso', interpreted_as: 'preciso', kind: 'typo' },
        { start: 21, end: 28, original: 'contato', interpreted_as: 'contrato', kind: 'context', reason_pt: 'Algo precisa ser renovado.' },
      ],
    },
  }))

  assert.ok(html.includes('🙂 '))
  assert.match(html, /<mark[^>]*>Presciso<\/mark>/)
  assert.match(html, /<mark[^>]*translation-mark-context[^>]*>contato<\/mark>/)
  assert.ok(html.includes('Presciso → preciso'))
  assert.ok(html.includes('contato → contrato'))
  assert.ok(html.includes('Erro de digitação'))
  assert.ok(html.includes('Leitura pelo contexto'))
  assert.ok(html.includes('Algo precisa ser renovado.'))
  assert.ok(html.includes('&lt;test&gt;'))
})

test('waits for the user to select a reading before showing the corresponding translation', async () => {
  const props = {
    text: 'I saw her duck.', sourceLanguage: 'en', targetLanguage: 'pt',
    result: {
      translation: '',
      alternatives: [
        { reading_pt: 'O animal', translation: 'Eu vi o pato dela.' },
        { reading_pt: 'O movimento', translation: 'Eu a vi se abaixar.' },
      ],
    },
  }
  const unselected = await renderToString(createSSRApp(TranslationResult, props))
  const selected = await renderToString(createSSRApp(TranslationResult, { ...props, modelValue: 1 }))

  assert.ok(unselected.includes('Escolha o sentido'))
  assert.ok(unselected.includes('O animal') && unselected.includes('O movimento'))
  assert.ok(!unselected.includes('Eu vi o pato dela.') && !unselected.includes('Eu a vi se abaixar.'))
  assert.ok(selected.includes('Eu a vi se abaixar.'))
  assert.ok(!selected.includes('Eu vi o pato dela.'))
})
