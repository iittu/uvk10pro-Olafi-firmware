// Optional add-ons keyed by the SHA-256 of the tested firmware manifest.
// Paths are relative to Studio. Keep published paths immutable for older tabs.
export const appPacks = {
  "41f6b609e77b699e332bc29ebc529ddb4bd1ded11c7044c1cb9ad6d74ff9a406": [
    {
      "id": "aprsedit",
      "name": "APRS Edit",
      "label": "APRS Edit 1.7 · 共享配置与按键提示",
      "file": "apps/aprsedit-v1.7/APRSEdit.app",
      "code": 4064,
      "assets": 3824,
      "bytes": 7952,
      "sha256": "d34b9dee9eb0490ca629ca06efbdfd164ce76d16c0c4249ff62ebd7e06008196",
      "replaces": "de9f0ca4544d0db380757e75a84a33caf349ef6c4786ece91138bde6a1508a81"
    }
  ],
  "0e699cf67b0a598637e4d79f7670811fca6d3ae6add5f87e5c93ed89a237a430": [
    {
      "id": "pager_tx",
      "name": "Pager TX",
      "label": "Pager TX 1.2 · 中文传呼发射",
      "file": "apps/pager-tx-v1.2/PagerTX.app",
      "code": 4076,
      "assets": 698,
      "bytes": 4838,
      "sha256": "c0aeb0e6ae1ad193bd0338f03a8df00f7ad8f0321bf0edb00795254c59c5e5de",
      "replaces": "d42adfc8451638ec35c780e1e06e1d48dc7e2b0c39538f99d40b8856ceabcbe4"
    },
    {
      "id": "pager_rx",
      "name": "BB Pager RX",
      "label": "BB Pager RX 1.1 · 中文传呼接收",
      "file": "apps/pager-rx-v1.1/PagerRX.app",
      "code": 4080,
      "assets": 2554,
      "bytes": 6698,
      "sha256": "aa544dcb15f3872cc5e5128ffbc991bb1ed454de3c80fe952bd25447e8e5eb04",
      "replaces": "a09581f5a692c99a36ed8d315b7fdf630e6f5c88e0a7741c6020953665271d93"
    }
  ],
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
