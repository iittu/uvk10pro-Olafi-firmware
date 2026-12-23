// Optional add-ons keyed by the SHA-256 of the tested firmware manifest.
// Paths are relative to Studio. Keep published paths immutable for older tabs.
const mdc03 = {
  "id": "olafi_mdc",
  "name": "MDC1200",
  "label": "MDC1200 信令 0.3",
  "code": 2408,
  "assets": 0,
  "sha256": "a349e5b9d7a4f6cfa3ce7d6d360cdf18c19c608f3e912ba394ea82d49c0bed08",
  "file": "apps/olafi_mdc-v0.3/OlafiMDC.app",
  "bytes": 2472,
  "replaces": "00467e5a87f0b82b4eaa8a7ff85548e998d1d2b56a67ff2eed2aa7d48e5b5c5f"
};

export const appPacks = {
  "19b9decdc918e512ebf3149eb1e4e4b14c0380ce253b98661381863ac1243974": [
    {
      "id": "kisstnc",
      "name": "KISS TNC",
      "label": "KISS TNC 1.3 · 收发频率与发射亚音",
      "code": 3472,
      "assets": 339,
      "sha256": "20a656c18db98755463cc8fcc8c0731e089cb766671ef41397ccbe9238c589f1",
      "file": "apps/kisstnc-v1.3/KISSTNC.app",
      "bytes": 3875,
      "replaces": "96573c6775cec900c7043a7f4075e16dedc7470a38064b9050f18614a251c122"
    }
  ],
  "c7b3c67a4f28d449c3c23352aacfab1978cdcb8d81c2f93ee422450e2c1dd922": [mdc03],
  "86532ae6e63b74df74046f66e82718a6b63f07b8939b92df36dbd86b20c06ce0": [mdc03],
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
