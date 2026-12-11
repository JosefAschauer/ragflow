import { LanguageAbbreviation } from '@/constants/common';

// Pipeline preview strings of the lab edition, merged over each language's
// `translation` bundle by locales/config.ts. This file stays outside
// src/locales/: vite's manualChunks gives each src/locales/<name>.ts its own
// chunk, and that chunk, importing LanguageAbbreviation back from the
// locale-config chunk that imports it, fails at load (circular chunk import).
export const PipelinePreviewTranslations: Record<string, object> = {
  [LanguageAbbreviation.Ar]: {
    flow: {
      tokenizerRequired: 'الرجاء إضافة عقدة المفهرس أولاً',
      exportJson: 'تصدير JSON',
      viewResult: 'عرض النتيجة',
    },
  },
  [LanguageAbbreviation.Az]: {
    flow: {
      debugRunLimits:
        'Sazlama icrası axının xətasız işlədiyini yoxlayır: PDF faylının yalnız ilk 2 səhifəsi təhlil edilir (digər formatlarda bütün səhifələr təhlil edilir); hissələrə bölmə düyünü varsa, yalnız ilk 3 hissənin önbaxışı göstərilir; bilik tərtibi düyünü varsa, o, yalnız lokal olaraq işləyir və verilənlər dəstinin yenidən qurulmasını və ya bildiriş göndərilməsini başlatmır.',
      tokenizerRequired: 'Əvvəlcə indeksləşdirici düyününü əlavə edin',
      exportJson: 'JSON ixrac et',
      viewResult: 'Nəticəyə bax',
    },
  },
  [LanguageAbbreviation.Bg]: {
    flow: {
      tokenizerRequired: 'Моля, първо добавете възел Индексатор',
      exportJson: 'Експорт на JSON',
      viewResult: 'Преглед на резултат',
    },
  },
  [LanguageAbbreviation.De]: {
    flow: {
      tokenizerRequired: 'Bitte fügen Sie zuerst den Indexer-Knoten hinzu',
      exportJson: 'JSON exportieren',
      viewResult: 'Ergebnis anzeigen',
    },
  },
  [LanguageAbbreviation.En]: {
    flow: {
      debugRunLimits:
        'A debug run verifies that the flow executes without errors: PDF parses only the first 2 pages (other formats parse all pages); if a chunker node is present, only the first 3 chunks are previewed; if a knowledge-compiler node is present, it runs locally only and does not trigger a dataset rebuild or notification.',
      tokenizerRequired: 'Please add the Indexer node first',
      exportJson: 'Export JSON',
      viewResult: 'View result',
    },
  },
  [LanguageAbbreviation.Fr]: {
    flow: {
      tokenizerRequired: "Veuillez d'abord ajouter le nœud Indexeur",
      exportJson: 'Exporter JSON',
      viewResult: 'Voir le résultat',
    },
  },
  [LanguageAbbreviation.It]: {
    flow: {
      tokenizerRequired: 'Aggiungi prima il nodo Indicizzatore',
      exportJson: 'Esporta JSON',
      viewResult: 'Visualizza risultato',
    },
  },
  [LanguageAbbreviation.Ja]: {
    flow: {
      tokenizerRequired: '先にインデクサーノードを追加してください',
      exportJson: 'JSONをエクスポート',
      viewResult: '結果を表示',
    },
  },
  [LanguageAbbreviation.Ko]: {
    flow: {
      debugRunLimits:
        '디버그 실행은 플로우가 오류 없이 실행되는지 확인합니다. PDF는 처음 2페이지만 파싱하며(다른 형식은 모든 페이지를 파싱), Chunker 노드가 있으면 처음 3개 chunk만 미리 보여 주고, Knowledge Compiler 노드가 있으면 로컬에서만 실행되어 데이터셋 재구성이나 알림을 트리거하지 않습니다.',
      tokenizerRequired: '인덱서 노드를 먼저 추가해 주세요',
      exportJson: 'JSON 내보내기',
      viewResult: '결과 보기',
    },
  },
  [LanguageAbbreviation.Ru]: {
    flow: {
      tokenizerRequired: 'Сначала добавьте узел индексатора',
      exportJson: 'Экспорт JSON',
      viewResult: 'Результат',
    },
  },
  [LanguageAbbreviation.Tr]: {
    flow: {
      debugRunLimits:
        'Hata ayıklama çalıştırması, akışın hatasız yürüdüğünü doğrular: PDF yalnızca ilk 2 sayfayı ayrıştırır (diğer biçimlerde tüm sayfalar ayrıştırılır); bir parçalayıcı düğüm varsa yalnızca ilk 3 parça önizlenir; bir bilgi derleyici düğümü varsa yalnızca yerel olarak çalışır, dataset yeniden oluşturma veya bildirim tetiklemez.',
      tokenizerRequired: 'Lütfen önce İndeksleyici düğümü ekleyin',
      exportJson: 'JSON dışa aktar',
      viewResult: 'Sonucu görüntüle',
    },
  },
  [LanguageAbbreviation.Uz]: {
    flow: {
      debugRunLimits:
        'Sinov ishga tushirish oqim xatosiz bajarilishini tekshiradi: PDF faqat birinchi 2 sahifani tahlil qiladi (boshqa formatlar barcha sahifalarni); bo‘laklagich tugun mavjud bo‘lsa, faqat birinchi 3 bo‘lak ko‘rsatiladi; bilim kompilyatori tuguni mavjud bo‘lsa, u faqat lokal ishlaydi va to‘plamni qayta qurish yoki bildirishnomani ishga tushirmaydi.',
      tokenizerRequired: 'Iltimos, avval Indekslashchi tugunini qo‘shing',
      exportJson: 'JSON eksport',
      viewResult: 'Natijani ko‘rish',
    },
  },
  [LanguageAbbreviation.Zh]: {
    flow: {
      debugRunLimits:
        '调试运行用于验证流程能否正常执行：PDF 仅解析前 2 页（其他格式解析全部）；若含分块节点，仅取前 3 个分块预览；若含知识编译节点，仅本地验证、不会触发知识库重建或通知。',
      tokenizerRequired: '请先添加索引器节点',
      exportJson: '导出 JSON',
      viewResult: '查看结果',
    },
  },
};
