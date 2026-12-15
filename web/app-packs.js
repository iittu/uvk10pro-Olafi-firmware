// Optional add-ons keyed by the SHA-256 of the tested firmware manifest.
// Paths are relative to Studio. Keep published paths immutable for older tabs.
export const appPacks = {
  "693d15ee9f408e4fe50162ae3000f59418cc801d8492724203598cf0669b0aab": [
    {
      "id": "pager_tx",
      "name": "Pager TX",
      "label": "Pager TX · POCSAG 传呼发射",
      "file": "apps/pager-v1.0.0/PagerTX.app",
      "bytes": 4568,
      "sha256": "4cc2cbf3f52c849b8905a14e35435cafe31e598b23f395090e7f77397d082fe8"
    },
    {
      "id": "pager_rx",
      "name": "BB Pager RX",
      "label": "BB Pager RX · 个人传呼机",
      "file": "apps/pager-v1.0.0/PagerRX.app",
      "bytes": 4684,
      "sha256": "a09581f5a692c99a36ed8d315b7fdf630e6f5c88e0a7741c6020953665271d93"
    }
  ]
};
