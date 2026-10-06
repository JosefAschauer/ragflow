# D6 audit tools rerun (fixed d6_selfcheck.py, d6_audit.sh, d6_compare.py)
s1 and o2-docling lab points re-exported after scenario 5 (chunk ids unchanged: no re-record needed).
## s1 audit rc=0 (doc ab3b97724fb54aa1bcbcef07760b5945)
```
-- minio bucket prefix ragflow-go/8d0d624bd93e41dda138c4dc4873c03b/ (every object: INVENTORIED for this document, SOURCE for a .pdf, else UNACCOUNTED; key size sha256)
INVENTORIED 8d0d624bd93e41dda138c4dc4873c03b/dcb4a38e13a2077b 7796 20eb2c4fa69e68e79c83b15bf85f25f984f78a6a19564307e199ecb94892611f
SOURCE 8d0d624bd93e41dda138c4dc4873c03b/outline-fixture.pdf 3017 a6ddce95158f9da3fc86e7d69646c686ed38569fd3bbcd6b2df21b2495adb68d
listed 2 object(s); unaccounted 0
```
### s1 selfcheck
```
recordings: 1 and 1 chunks; same ids True; non-volatile fields that differ []; objects 1 and 1, equal True
chunk ids: recorded 1, lab points 1, equal True
recorded fields absent or unequal in the lab over 1 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 1, 'text_lexical_generation_kwd': 1}
objects: recorded 1, stored 1, keys equal True, bytes equal True
determinism:
  stable chunks (identical minus volatile in both recordings): 1 of 1 and 1
  stable chunks in the lab with all fields equal: 1 of 1
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 1 of 1 and 1; of those stored identically: 1
SELF-CONSISTENT
selfcheck rc=0
```
## o1-docling audit rc=0 (doc ed914b5f3b2347bab65db61001925849)
```
-- minio bucket prefix ragflow-go/6f3b5791a7da480ba5e92d3005268ba0/ (every object: INVENTORIED for this document, SOURCE for a .pdf, else UNACCOUNTED; key size sha256)
INVENTORIED 6f3b5791a7da480ba5e92d3005268ba0/324c3210dae88568 81710 dd6bf656e0205217a4bb30800b2c5f95cc01499ebf37b4dd92a1ee6dd4516a64
INVENTORIED 6f3b5791a7da480ba5e92d3005268ba0/59f90301bbfd416a 73508 3209b185d1a728b55e9abc9e7e5d17cae2a4ea71b6a4ff4d69cfbeb56152fb4a
INVENTORIED 6f3b5791a7da480ba5e92d3005268ba0/5e480cd7f106c335 25363 727842c9a4287ad8648425131a42291c1846c9d46f0c726b0dfccdf56aac80df
INVENTORIED 6f3b5791a7da480ba5e92d3005268ba0/5e480cd7f106c335.display.v1 25721 23432d9bff43e4205a48c167779329d6b8a0ec23180344c01f3a014bfbecf4f6
INVENTORIED 6f3b5791a7da480ba5e92d3005268ba0/72b696ab54355590 11066 3d1e357fb6441670b75abf3176baf63a1bc2119c3e81ab39d2800f1d5ec20023
SOURCE 6f3b5791a7da480ba5e92d3005268ba0/Dividing the Sky -- Rudiger Plantiko -- d4c9a21d66f6b5843b19fa943e483da3 -- Anna’s Archive.pdf 412076 7486eb7efedd07de3f18cb147053502d60f102310dc0dfc68b26361feea2e7c1
INVENTORIED 6f3b5791a7da480ba5e92d3005268ba0/b2fd4d979e005a5b 4524 590b7cf60584fe9330446b32c0b7b6e1d87dcfd9536266e99d5fbe09fd2de0fb
INVENTORIED 6f3b5791a7da480ba5e92d3005268ba0/be93ff0a3c89bf27 64063 e21052f437cb57203a462e87df0dab279bf5114a9202318d11b32f9f50068114
listed 8 object(s); unaccounted 0
```
### o1-docling selfcheck
```
recordings: 6 and 6 chunks; same ids True; non-volatile fields that differ []; objects 7 and 7, equal True
chunk ids: recorded 6, lab points 6, equal True
recorded fields absent or unequal in the lab over 6 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 6, 'text_lexical_generation_kwd': 6}
objects: recorded 7, stored 7, keys equal True, bytes equal True
determinism:
  stable chunks (identical minus volatile in both recordings): 6 of 6 and 6
  stable chunks in the lab with all fields equal: 6 of 6
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 7 of 7 and 7; of those stored identically: 7
SELF-CONSISTENT
selfcheck rc=0
```
## o1-deepdoc audit rc=0 (doc 2581c5bbb7f84c6491fb883db4aac71f)
```
-- minio bucket prefix ragflow-go/fa0389b973804e22b6d9a593b37acf3b/ (every object: INVENTORIED for this document, SOURCE for a .pdf, else UNACCOUNTED; key size sha256)
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/0229462efeb82c2f 126446 62887f0fd8f766365277e27b69ccc6d123f52c50e93cd6850507b61bafd04874
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/06bce3ec5897e94c 33850 899ced9ebe7c64bca3fae78a5a28efa12bae67691a3be06467ccdf94751f62ab
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/06c45573755bbb18 51141 a4e29e636063b1309980ab430533239df140c08098619f75ef5f2f10dff9b488
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/08377df606351e1f 499785 50a1809efd1a6e52d539e3b458aaa8ae10685d6639c59b050dc6a9491692422e
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/088c66595769deda 513806 23cf695d6e93b186a0875f601e58153bf5d4a8c701002cf54ed3ff0ae7ea40da
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/0acb0924e2590d07 425196 f82e3ebb5ddfcff61fba1cdbda8ba17ef51c38436b1a74d962b6635f2c8954fd
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/0e72b0050344f1d6 465995 ebcb95c2733296c3096e6e06c3e6be8b942a3e71a7539f702198a276e92ff937
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/1c995c9cf9e1a5ab 510441 ba84512af4efab5e6aef601126cf8b0bfb594393be992849dc265a6cb060fed0
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/1e23ec58dbd75910 81184 31b837eec854ffb97769c57bcfcd3e8e2ee54b49fd9f5eeab8891135c0162f2b
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/1edaf97248dae208 480626 09e27b244c0d95dd4336c56eb57d59801cbe2fa51518d040e575d1f292bab3ec
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/2580c5357733fa07 501001 c4238f25b8f0fd0b39a04ab219334f985666b82405d106b7356995f6379c6d5c
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/27a1af891121a002 32326 d63c266bab193e33538579bf8478e5418b9ab73801e5fbe2f3aa5452c2a34e3f
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/2a5553f6e8fcdcdf 458413 3c1220d978ea6fbd83c64eac7ee9361b019a6fb9b175549c9b2f23af39775aad
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/2c10bed2078ae8f0 458095 b109b680773afd3df4bc8d4bb906cf530ed326bd26cf943969e38ff03824e78b
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/2d43d586c830dfbb 480837 0231324986b23a78923c8fb9500df9b74b8e6602d7f415537a7c67f02e8df4f9
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/30f3ede446bdf9be 3034 a81178822cdae4b0f5065196b414f6752db7b390a2ab14c27e085108827a858f
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/3fff9927d2a61a0a 474030 8eb2621c26d581c26f73207aed709b2f84fb2d9d4a680fbc9a8d2e2f0c95977a
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/41609e886b65b52f 41151 d521300cc87b33c34411109ee4e533db9aa7e6106dd20363ec399a4e03e7bef1
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/4382300839681d2d 503799 d461079bce5d9214024c9b9db21e9463ef4218a934b00cfb62e1691771e730d7
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/43a1ad85d3ffab1e 500187 f20f3157ccfd2e694a9d1e88dd213883c348a15d581854b1b309c17151c0dc81
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/451a5e1fe03b8918 352078 58c6e82472d2618275432f21078015e7bc909932fd9b5a061d42b5def94f4652
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/4a54280cea12acfa 4287 c97934475ab9b9dbb2a86d613e16280b0ab1663ebae9d98a46f07afafb8c475b
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/50b8e014ef27342e 5664 56b56bf2877c9fa35592acfca2a29e94124eafefd991a78c85174dd7ab07ac21
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/5807eb21b4bc1425 433900 aeda95eb91a0d4a35d7762385edd237c8dd47dcb54beb98895a8c4ed03cbf728
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/5c484b7b4616ada9 454142 b5c8d177170a071127d1cf1630c58e3a94d5ad85775712882f7fcf7e1fbdce44
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/5c935b88be90a5e4 484146 f4c65548be90d85060bab2e593a4a46109d27e25ca9aec2db3c50a1a9e0fabaa
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/5d893cb80b041c08 4048 fa1b960f461e76be17a75183bd9097e39a8d425814039b0aa02735815fc03c05
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/5f0e16b5882474c2 124054 0f7cb5babb90b8c4d703d4ed6b151fa8b4985cb4ae8cad246f361e0dbe8888f4
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/64ac0871ebf0ccdc 66458 d3cc8fe51a8aa34708f55cf3cd265725e8f1050e7ec1ec9825744fb34c2728d2
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/6e7c28c2f626ed1f 481399 84026662eccd424cc82b05642d8cb219f43597f90c55ab7f3687eb190c9803fe
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/7617acc6fc71b55c 446823 8cf2bb06ecccecfa564d73ca7d04b8fa0454950c91e0776b95a67863afd6bb13
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/78380ba29b94c57b 25934 606bd7200216f55f3fe9a5dc4b87520744b53ac1000c0903f6df9a64e407a5b5
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/84ff5561d13b8726 509736 8b32084896dc21f97633067446cbd4352c3e7fb92620f7e468ed2244b52af56c
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/983324ba93f55cde 539398 03d22625966bb33151817bc1cc1fba90199d5adddbe108ee9b47f8c175800b52
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/9f8cf7d2b0effaf4 498367 04028e01e080e89f5d644598d664a69306c3c538901a96ebc918104ce5246085
SOURCE fa0389b973804e22b6d9a593b37acf3b/Dividing the Sky -- Rudiger Plantiko -- d4c9a21d66f6b5843b19fa943e483da3 -- Anna’s Archive.pdf 412076 7486eb7efedd07de3f18cb147053502d60f102310dc0dfc68b26361feea2e7c1
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/a97286e72b9cff3a 43486 c3009479d69a63b51b5eeed3e5aa26f591dd11dd5a3899c917b3578db1890be5
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/aab0debb82ae84a9 229412 9aaab1c64b358e38f762e52e2f943b1e984efd072ba758fa0c9e0618c80a180c
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/b3998b5a4b76cc8f 111390 aea6b6fca94aa6da550a62de8fb8b274b84dabddcd4e4c43e473693aaae0523f
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/ba2b7765a54ba7b1 42205 b51a3f2cb045a9ea7df7dfae97ae462ad8c11270a4531c890682b4a453f9036d
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/bb486ad09c813e3d 5054 f5ecb283f427de11338cf3ae3b0930d5a03473a52900757e681a26d8dc15a409
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/bf4d27824116ed0a 507093 2cd67d66d38602432a6c21389979e8d527dbfe59cfb2051312b08948319c01d9
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/c1330e1ab405f84b 11944 674f3c600399180ed39473f738f015826027a83d7f9dd1be08f8134eaaa17eac
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/d58f8129f56ac3eb 125934 82a787274d573a15ec6a65eee823999527de2b080860963ee0811ed2beeb2bf2
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/db562a9377e5c095 5527 8e81aeaf6a305fded8495e3eec73f9cb974e1eb47a3beb513a9da5655e2e964a
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/dba8bb9363c80d27 15538 ede673f7bd3a17164b99a634077939e0d9dfe5fc45467766452b76a995a8560e
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/e0ac387f63627278 430711 c2c12b99e64ad8ebeb68f8d4a3c4885916cf9310aa54d1b21b85457ff37026e4
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/ec26d2c170acf79a 27562 0e91961183a2e30ff198d47a06f307485198e6d86b85e2c2b07b5c0d88ed1aa9
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/f69617a9eb0ef1e9 114466 ef4ce9d3db892fff4523c56e8f479179a221cc0b6c372668d3a2c50e0683066d
INVENTORIED fa0389b973804e22b6d9a593b37acf3b/fc2ec4e82788f9a4 1679 0b5820ecc5cb73c63742690e1b47d03bdb67e66d8eeae207696b587e9ef691cc
listed 50 object(s); unaccounted 0
```
### o1-deepdoc selfcheck
```
recordings: 49 and 49 chunks; same ids False; non-volatile fields that differ ['source_blocks_json']; objects 49 and 49, equal False
chunk ids: recorded 49, lab points 49, equal False
recorded fields absent or unequal in the lab over 31 common chunks: {'source_blocks_json': 3}
applier additions (lab-only fields) by name and chunk count: {'available_int': 31, 'text_lexical_generation_kwd': 31}
objects: recorded 49, stored 49, keys equal False, bytes equal False
determinism:
  stable chunks (identical minus volatile in both recordings): 28 of 49 and 49
  stable chunks in the lab with all fields equal: 28 of 28
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 21; matching a variant of either recording exactly: 20
  stable objects (same key, size, sha in both recordings): 31 of 49 and 49; of those stored identically: 31
UNRESOLVED (recordings differ: determinism limit not separable)
selfcheck rc=1
```
## o2-docling audit rc=0 (doc d523fbccf0bb4f28a67085c285c19856)
```
-- minio bucket prefix ragflow-go/274cb2ad7aa845309505d9466aface9c/ (every object: INVENTORIED for this document, SOURCE for a .pdf, else UNACCOUNTED; key size sha256)
INVENTORIED 274cb2ad7aa845309505d9466aface9c/081df4272b3dfa64 11247 3610a512f71bf7d689ca5b3fdb833596662e70013812cafa73433882c7993f45
INVENTORIED 274cb2ad7aa845309505d9466aface9c/0b75194b8814f6b3 12967 56e66b05256b9b75ab471aeb44c8eb29233b3d0974b00870021234e067f22496
INVENTORIED 274cb2ad7aa845309505d9466aface9c/1aa93795746b7e51 18896 84fe59d9d0aaa37840dcb7b22bac98d05409f59a8fec6c3f08b5449a301bba96
INVENTORIED 274cb2ad7aa845309505d9466aface9c/2051243c7d4b1fe8 704 20137da34e07ab48152216a646b82501cf06a566927dc12e4025cf12b181ac04
INVENTORIED 274cb2ad7aa845309505d9466aface9c/28e384a83541c210 49458 c09fb8657746346baeb61eb0e86fa9d6c1956e22e81ee30af8e9a96841156282
INVENTORIED 274cb2ad7aa845309505d9466aface9c/2ca93658ea64a3de 36883 b7f03b11f74fd9e81a5a7e6d9ff8bd274e99589514847e112fbf3308ec711f8f
INVENTORIED 274cb2ad7aa845309505d9466aface9c/37adabe1598a9a17 41217 42377b52212382b19c0b7955e2da3b75a672777b0a9299b678bf9f41281bd733
INVENTORIED 274cb2ad7aa845309505d9466aface9c/47a6c3ecdbfc75ba 43095 810fefc08d05981cd7300a3021669d7edcb3de3b2cc2f630239eec89ef0717b9
INVENTORIED 274cb2ad7aa845309505d9466aface9c/4de18132be77e417 37237 33ab9d348e9c44e1683c864220ac6203adebdacb4a501fb6c8518c3ce738ddc4
INVENTORIED 274cb2ad7aa845309505d9466aface9c/5c4950b1da5cd3a0 28437 edca2a9da385178761fe40e0fb095eefb41f8cc8df106e0b79a67891402491b5
INVENTORIED 274cb2ad7aa845309505d9466aface9c/6e972b3e1ce5fe5e 11575 4173d85c94f705277a685b0734a5794186ecedd587386eafff2c24511c7337dd
INVENTORIED 274cb2ad7aa845309505d9466aface9c/71d5ffa8e0ce793a 5408 343818f5f26cf47f393d1e2c85be8e4ec484b10dc7388b77337706498aa59d75
INVENTORIED 274cb2ad7aa845309505d9466aface9c/77a0faf2f713a35d 36986 cc9f574394f5ea6f71cb24b681c19baa56a09628b72b37f053a1b0119360bd18
INVENTORIED 274cb2ad7aa845309505d9466aface9c/783784369a2c3ada 48364 f23cf4604e649b58cc79be8636d824b86d5e440fd95e52deb7dffae58a1be966
INVENTORIED 274cb2ad7aa845309505d9466aface9c/7f221886011cc707 55438 1d5326e07d37b8649d84bc23078444c17ce0c4df46daf3355460f1534d4becdb
INVENTORIED 274cb2ad7aa845309505d9466aface9c/84f4f317eead4172 59548 1fb8db90903d4059b522c8a23070679296820ac3d21942c919801431c0c0eec4
INVENTORIED 274cb2ad7aa845309505d9466aface9c/8e8fbc04a8ac3d42 27482 4f36ea36887ce93cc0b50501e45d767a59298fc176dfb5e29806649341fcd1f1
INVENTORIED 274cb2ad7aa845309505d9466aface9c/9835bbc7b302e998 47730 118e6f0193f83f54f8f53aeb2976c78394625091719fbad74f973b1f0d359ae1
SOURCE 274cb2ad7aa845309505d9466aface9c/The Conquest Of Civilization -- James Henry Breasted -- 1938 -- d8bd47a0fb92098673ee123dc57f0b8f -- Anna’s Archive.pdf 41237184 b932e06e976bef3786ca0512767291eab950e4be7d8b5f474581d33cb2f27d1b
INVENTORIED 274cb2ad7aa845309505d9466aface9c/a100f69ab3833ea6 39955 3164e8ae5f99bccbef9076613bddf8baa5e9e97bece07f3203168fedd9d22447
INVENTORIED 274cb2ad7aa845309505d9466aface9c/a649856f7e588a18 7946 489ffb699238720095c96d88ed25fc08414ebc48b9263e1bfd834df17f170a25
INVENTORIED 274cb2ad7aa845309505d9466aface9c/ac0737c40f22fd9f 7215 b9b6bd3f4069171555d1d3afb58f4566b8806adc146d6d0c5e5181251982cffe
INVENTORIED 274cb2ad7aa845309505d9466aface9c/addfa9daad96db1a 12654 6acba8ff68657998488c93eb300457a9cb15cff82695d0d25392c6855d5be076
INVENTORIED 274cb2ad7aa845309505d9466aface9c/aefbb6f81c11115c 14136 4b5d144137105478f0b742d8b93e97c3c9f6ee871fdeb6c8a0db41354edceeae
INVENTORIED 274cb2ad7aa845309505d9466aface9c/c8a5b68264528865 35918 27a46d40dfaba53208c0728a6b0a703e6e9ccc32ca0ad4cd1fc7745b21b17bc4
INVENTORIED 274cb2ad7aa845309505d9466aface9c/e7ab55003f826c4b 54863 6282f1dc547d9ec5906fac0f2781cb91bb48694353ab585bd80115018a8693d3
listed 26 object(s); unaccounted 0
```
### o2-docling selfcheck
```
recordings: 25 and 25 chunks; same ids True; non-volatile fields that differ []; objects 25 and 25, equal True
chunk ids: recorded 25, lab points 25, equal True
recorded fields absent or unequal in the lab over 25 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 25, 'text_lexical_generation_kwd': 25}
objects: recorded 25, stored 25, keys equal True, bytes equal True
determinism:
  stable chunks (identical minus volatile in both recordings): 25 of 25 and 25
  stable chunks in the lab with all fields equal: 25 of 25
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 25 of 25 and 25; of those stored identically: 25
SELF-CONSISTENT
selfcheck rc=0
```
## o2-deepdoc audit rc=0 (doc 364b4e53e67e40b19f10677e45c6f91f)
```
-- minio bucket prefix ragflow-go/0a8d6dc7dec54dd28db943e3848561ba/ (every object: INVENTORIED for this document, SOURCE for a .pdf, else UNACCOUNTED; key size sha256)
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/170a1bcf8520bb20 241395 99c8aeb747ef02b77dd548bbdfacdaecae700088b96930b5b304c5c8887d06c7
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/172f1fd8c826cc32 299153 613c4fefd806431c3fb48cd24dd177dd5bfe80612dd0afff9771dcf169958041
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/178ecec57cf63537 349993 15ae4013dae7f01f2baaf3c868780927cb182fe69e5be16edc73715ef17835db
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/1b4684c27a6c5a7b 80605 fda1ba0f6a6fc474d55334add80eaa0fa80f5aa2072c77447be0f9aa1cc69a9a
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/22bc1a7cc4493ef2 15523 02d29d9718262031e1bfc755f8f63276e85297a67a5a620c7e0095e9232ffadd
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/260820591805019c 64397 37a87fc11e219cba9a6b135e08df2f1e2d991d6f2ef41b9c35014cca338df281
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/381925960e984bab 95378 fd6fbf3370ed638629abe468756e585338e4710ae9369ea2f5655a2a2b38a910
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/409773e3020106db 197630 c835de8f8859fdd7b0b54f6c7bbb7da96924e7f11ff71f30e41a1bfd56ccb770
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/4c397ca0e47930df 293470 4387f6b1656879cc602bf47fc60395fd118d23513a43ba59a0086ad34b216c6f
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/52417bb73336bfb8 257416 60c3e80a3c506b883ef01c8ac408afb2a092a8aff5391f27e0889cd160572298
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/55786339ed1fd1ec 307920 0b01b7f82ba7d8e28ed5f66ae59c6571263cc7ec219ad7bc1b20ca4e84085071
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/56163443bf192839 289897 682b8585e95859a0568d4db198d156437c1639259d747e68b18c9532efe5b1de
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/57191e3f3711a651 320074 e9f5837e8c5b8be5ed4f3cc44106e15829975913f6ea4d598fd6f98905f1cb02
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/58241e1cae9683a0 454075 703b998c08b8523d4ad5a431a2544ebbe8cc37a8eb70ba39ef27acf9f1fcc73c
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/5b84827b6c862e7d 136550 88b8d43513365b041357fbd085094ac90464d9438cbfb091d09f5a915054845e
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/5dde0990bbd1e378 346752 48e66b1830d016c91ca9e22ca509f147f217a95ffc31bb62f696b8100d145a33
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/647763979274add6 72016 2785f74ffd320573961bf4bec04e73fcaea1f85e1ce991608bdb3f382028d09b
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/6f54255df4e4abf6 333426 94b9885bc624ea5bb86d6384b3bb7b34c59a72a2cf3e69f3a501a6ee9fc73685
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/73c561ab8ca77802 311959 efb916936c9e7378c698145f924aeb5a79857141978a63eac5cb37a062aad08d
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/7a04d75578356d00 313479 75a1021101a8e943d087e9f84aee9d1d5c3b92863aebc3bcdef2f0d026062520
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/7a7ddf288fe7e2a6 354440 5a29f89d4a5e978d83ca31daf27bcfeef6b7894ec1a949964ade577ac7d82099
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/7c6ea15795feb665 20648 2e8daee1e5bf34e44f5ae685e3cb0ed013c2249902d1c9a47a33748363d86e25
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/837307bcd73d3d5f 345424 5ec5ffc77610bfc09444366d6031596d37cbb06e10b3246b5ecbd2bcf56d55e1
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/84599948babef6e9 285947 d60bd135d0a2f64710c404cc3bc5fbbbebe0ef386dcc41e8d59b8fa52dd5a1a0
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/89ff4e700ec40c30 75760 88c56122f1829c32496353058fada4ae8b91c37378848968cd366ff486279233
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/9946ba6055411c32 340065 845efc978f2562e535b1816794ccac375fcf6e57643d31fd30cf8674bd08f4ad
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/9a8c29dc0917fa4a 216971 f057f0ca93805849d816b443849929f691fdd723ef3df38ad2409be576eb33bb
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/9ddd135089bcdf5e 8241 8ec8b1fcdcd5f3d66a3061f7e2f1143cad45a798a23eef1fbcfa2aa84ab5d130
SOURCE 0a8d6dc7dec54dd28db943e3848561ba/The Conquest Of Civilization -- James Henry Breasted -- 1938 -- d8bd47a0fb92098673ee123dc57f0b8f -- Anna’s Archive.pdf 41237184 b932e06e976bef3786ca0512767291eab950e4be7d8b5f474581d33cb2f27d1b
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/a952d0e2278d3cde 247901 d6f32ebd11c08f320fc4ed529d7a453bd64d27f4c5842fcf6300b0baa9a30efe
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/ac9ba05188fc322f 284156 5cf0f76b31f9caf2ade2771057ffc2e5615854c8036f61caa8bc17d3e77d3bb5
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/ad72215620f215fb 318319 9ffa79d60b2635af605e89133b94aa4d9decb0af345f455f5e8ce2023568edf6
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/c350791b7455117a 108168 4d9d5413ee4f6c321cf33b854aec2cb36abb849bf1c96a7681b4e0865d042a2d
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/cdc6f092083bceff 8842 abcd37e5192b12a562054a89825ab7c33f858b1c7c83bc127dfdcc267fe521e9
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/d382e6958a1f6ab9 329522 c82d64774b2c9f538a71e0bd7549e8637a574eceefe992ed27d7ebb4ac579861
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/d45696077f866b15 351673 e8bfb40e222fa5611bfd2c13decbe80235a32963c5550fedf113feeadcfad65c
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/e91034aa247142b4 342915 0b2d209b931146880e2483fd22ea0b9201ce7d315039b4147011033ddf4f7022
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/ee47cf15096df68f 395186 79810dd675cf2e0e23f294c8141f894f6cc5c9d69d73996f2d2bbdfbd5461dee
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/f1e7a2c91319954f 292286 115dc40ee8944f387e44c41b5c45d34257bed84714d233647d981f7a725f852c
INVENTORIED 0a8d6dc7dec54dd28db943e3848561ba/f351e83e92a61940 97258 b49c8f37e88fbbf622e349e82a10a82e1bde57abab12c8a135bb79877ad01886
listed 40 object(s); unaccounted 0
```
### o2-deepdoc selfcheck
```
recordings: 39 and 39 chunks; same ids False; non-volatile fields that differ []; objects 39 and 39, equal False
chunk ids: recorded 39, lab points 39, equal False
recorded fields absent or unequal in the lab over 34 common chunks: {'source_blocks_json': 1}
applier additions (lab-only fields) by name and chunk count: {'available_int': 34, 'text_lexical_generation_kwd': 34}
objects: recorded 39, stored 39, keys equal False, bytes equal False
determinism:
  stable chunks (identical minus volatile in both recordings): 37 of 39 and 39
  stable chunks in the lab with all fields equal: 33 of 37
  stable ids missing from the lab: ['2f2eae4925efd321', '89d6f4ea4c47b4a1', 'aa99b3dde7f11ff3']
  stable ids that differ from the lab (field names): {'5b84827b6c862e7d': ['source_blocks_json']}
  lab chunks outside the stable set: 5; matching a variant of either recording exactly: 1
  stable objects (same key, size, sha in both recordings): 37 of 39 and 39; of those stored identically: 34
UNRESOLVED (recordings differ: determinism limit not separable)
selfcheck rc=1
```
## s6 audit rc=0
```
doc=017886f9cab54d5689f06773cb4aa375 kb=59a5111b0fd241bab3521730c5964c30 tenant=b6d5c4fe0e4445399d07b8102c27d857
-- document (status progress chunk_num token_num process_duration)
-- knowledge base counters vs sums (doc_num chunk_num token_num | docs chunks tokens)
3	3	303	3	3	303
-- ingestion task
-- ledger (from_page to_page progress)
-- inventory rows / document config rows
0	0
-- run log (operation_status progress_msg)
2	
-- task log (event phase message)
-- qdrant text points / metadata point / metadata keys
0 0
-- minio objects of the inventory (key size sha256); the lab stores logical bucket B under ragflow-go/B/
-- minio bucket prefix ragflow-go/59a5111b0fd241bab3521730c5964c30/ (every object: INVENTORIED for this document, SOURCE for a .pdf, else UNACCOUNTED; key size sha256)
UNACCOUNTED 59a5111b0fd241bab3521730c5964c30/1279be7784c36e74 116899 eff7c9f18bfdcc67caab423dcdcff8d03e6c17b6acebd2183a8af599f5fb4de1
UNACCOUNTED 59a5111b0fd241bab3521730c5964c30/5687fc4ae4cb095b 117899 770bb292df57d450cf139fc5d9f099f0d497ca157ff7098a40e9f429f8c0c6ca
UNACCOUNTED 59a5111b0fd241bab3521730c5964c30/67be8035fa1e4db5 65391 c689683a84663fb3d840927f328d57ac74e168ce812d8265a16318fa9db1fd35
SOURCE 59a5111b0fd241bab3521730c5964c30/thirty-pages(1).pdf 15580 3869d82347bb200c3bf01beeb3bc119fb5b97f8246b2d24590446cbfc26049a4
SOURCE 59a5111b0fd241bab3521730c5964c30/thirty-pages(3).pdf 15580 3869d82347bb200c3bf01beeb3bc119fb5b97f8246b2d24590446cbfc26049a4
SOURCE 59a5111b0fd241bab3521730c5964c30/thirty-pages.pdf 15580 3869d82347bb200c3bf01beeb3bc119fb5b97f8246b2d24590446cbfc26049a4
listed 6 object(s); unaccounted 3
-- kvrocks run lease forkrun_017886f9cab54d5689f06773cb4aa375 (1 = held)
0
-- nats consumer
{"name": "RAGFLOW_CONSUMER", "pending": 0, "ack_pending": 0, "redelivered": 0, "delivered": 28}
```
## compare
### o1-docling
```
in scope: production 29, lab 3
matched keys 3; production only [(6, 0), (7, 0), (8, 0), (10, 0), (11, 0), (11, 1), (12, 0), (13, 0), (13, 1), (15, 0), (16, 0), (17, 0), (18, 0), (20, 0), (23, 0), (25, 0), (28, 0), (29, 0), (30, 0), (31, 0), (32, 0), (33, 0), (35, 0), (36, 0), (37, 0), (37, 1)]; lab only []
fields equal over matched keys: {"content_with_weight": 0, "content_ltks": 0, "content_sm_ltks": 0, "title_tks": 3, "title_sm_tks": 3, "page_num_int": 0, "position_int": 0, "top_int": 0, "available_int": 0, "source_blocks_json": 0, "img_id": 3}
whole-scope text similarity 0.1792; identical False; sha prod 892eb31627 lab 460d32c578
  (1, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.998; pages prod [1]..[3] lab [1]..[3]
  (3, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.879; pages prod [3]..[5] lab [3]..[4]
  (5, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.701; pages prod [5]..[6] lab [5]..[5]
```
### o1-deepdoc
```
in scope: production 29, lab 25
matched keys 17; production only [(3, 0), (8, 0), (11, 1), (13, 0), (13, 1), (16, 0), (20, 0), (23, 0), (25, 0), (28, 0), (36, 0), (37, 1)]; lab only [(4, 0), (9, 0), (14, 0), (22, 0), (24, 0), (26, 0), (34, 0), (38, 0)]
fields equal over matched keys: {"content_with_weight": 0, "content_ltks": 0, "content_sm_ltks": 0, "title_tks": 17, "title_sm_tks": 17, "page_num_int": 0, "position_int": 0, "top_int": 0, "available_int": 0, "source_blocks_json": 0, "img_id": 17}
whole-scope text similarity 0.8674; identical False; sha prod 892eb31627 lab d701c76ec3
  (1, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.781; pages prod [1]..[3] lab [1]..[4]
  (5, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.404; pages prod [5]..[6] lab [5]..[6]
  (6, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.363; pages prod [6]..[7] lab [6]..[7]
  (7, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.390; pages prod [7]..[8] lab [7]..[9]
  (10, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.097; pages prod [10]..[10] lab [10]..[11]
  (11, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.235; pages prod [11]..[11] lab [11]..[12]
  (12, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.723; pages prod [12]..[13] lab [12]..[14]
  (15, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.620; pages prod [15]..[16] lab [15]..[17]
  (17, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.634; pages prod [17]..[18] lab [17]..[18]
  (18, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.659; pages prod [18]..[20] lab [18]..[21]
  (29, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.571; pages prod [29]..[30] lab [29]..[30]
  (30, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.521; pages prod [30]..[31] lab [30]..[31]
  (31, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.554; pages prod [31]..[32] lab [31]..[32]
  (32, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.660; pages prod [32]..[33] lab [32]..[33]
  (33, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.631; pages prod [33]..[34] lab [33]..[34]
  (35, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.432; pages prod [35]..[35] lab [35]..[36]
  (37, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'page_num_int', 'position_int', 'top_int', 'available_int', 'source_blocks_json']; content ratio 0.064; pages prod [37]..[38] lab [37]..[37]
```
### o2-docling
```
in scope: production 26, lab 19
matched keys 12; production only [(102, 0), (103, 0), (104, 0), (106, 0), (107, 0), (114, 0), (115, 0), (117, 0), (118, 0), (120, 0), (126, 0), (128, 0), (129, 0), (131, 0)]; lab only [(100, 0), (101, 1), (101, 2), (112, 1), (113, 0), (121, 1), (124, 0)]
fields equal over matched keys: {"content_with_weight": 0, "content_ltks": 0, "content_sm_ltks": 0, "title_tks": 0, "title_sm_tks": 0, "page_num_int": 0, "position_int": 0, "top_int": 0, "available_int": 12, "source_blocks_json": 0, "img_id": 12}
whole-scope text similarity 0.5551; identical False; sha prod 03ca69d9b4 lab 075441e7f9
  (97, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.614; pages prod [97]..[98] lab [97]..[98]
  (98, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.324; pages prod [98]..[99] lab [98]..[99]
  (99, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.346; pages prod [99]..[100] lab [99]..[100]
  (101, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.026; pages prod [101]..[102] lab [101]..[101]
  (109, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.716; pages prod [109]..[110] lab [109]..[109]
  (110, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.504; pages prod [110]..[111] lab [110]..[110]
  (111, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.293; pages prod [111]..[112] lab [111]..[111]
  (112, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.762; pages prod [112]..[113] lab [112]..[113]
  (121, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.543; pages prod [121]..[122] lab [121]..[121]
  (122, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.942; pages prod [122]..[123] lab [122]..[123]
  (123, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.861; pages prod [123]..[124] lab [123]..[124]
  (125, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.085; pages prod [125]..[126] lab [125]..[125]
```
### o2-deepdoc
```
in scope: production 26, lab 25
matched keys 21; production only [(114, 0), (115, 0), (117, 0), (120, 0), (125, 0)]; lab only [(113, 0), (116, 0), (119, 0), (124, 0)]
fields equal over matched keys: {"content_with_weight": 0, "content_ltks": 0, "content_sm_ltks": 0, "title_tks": 0, "title_sm_tks": 0, "page_num_int": 1, "position_int": 0, "top_int": 0, "available_int": 21, "source_blocks_json": 0, "img_id": 21}
whole-scope text similarity 0.9632; identical False; sha prod 03ca69d9b4 lab d615d73f34
  (97, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.982; pages prod [97]..[98] lab [97]..[98]
  (98, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.994; pages prod [98]..[99] lab [98]..[99]
  (99, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.996; pages prod [99]..[100] lab [99]..[100]
  (101, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.989; pages prod [101]..[102] lab [101]..[102]
  (102, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.996; pages prod [102]..[103] lab [102]..[103]
  (103, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.947; pages prod [103]..[104] lab [103]..[104]
  (104, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.876; pages prod [104]..[106] lab [104]..[106]
  (106, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.940; pages prod [106]..[107] lab [106]..[107]
  (107, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.985; pages prod [107]..[108] lab [107]..[108]
  (109, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.984; pages prod [109]..[110] lab [109]..[110]
  (110, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.976; pages prod [110]..[111] lab [110]..[111]
  (111, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.962; pages prod [111]..[112] lab [111]..[112]
  (112, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.855; pages prod [112]..[113] lab [112]..[113]
  (118, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.623; pages prod [118]..[120] lab [118]..[119]
  (121, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.994; pages prod [121]..[122] lab [121]..[122]
  (122, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.990; pages prod [122]..[123] lab [122]..[123]
  (123, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.955; pages prod [123]..[124] lab [123]..[124]
  (126, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.978; pages prod [126]..[128] lab [126]..[128]
  (128, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.985; pages prod [128]..[129] lab [128]..[129]
  (129, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.553; pages prod [129]..[131] lab [129]..[131]
  (131, 0): differs in ['content_with_weight', 'content_ltks', 'content_sm_ltks', 'title_tks', 'title_sm_tks', 'page_num_int', 'position_int', 'top_int', 'source_blocks_json']; content ratio 0.597; pages prod [131]..[131] lab [131]..[131]
```

## s6 follow-up (manual query, no document text)
The 3 UNACCOUNTED keys of kb 59a5111b0fd241bab3521730c5964c30 (1279be7784c36e74, 5687fc4ae4cb095b, 67be8035fa1e4db5) are rows of fork_object_inventory for a different document in the same dataset (doc_id e2e6c6d7cfc94ac882526c52511e91df); none is unowned. The tool marks them UNACCOUNTED because it checks only the audited document's inventory.
