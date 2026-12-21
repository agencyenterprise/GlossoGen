# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/agencyenterprise/GlossoGen/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                                                                   |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|------------------------------------------------------------------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| src/glossogen/\_\_init\_\_.py                                                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/\_\_main\_\_.py                                                                          |        2 |        2 |        0 |        0 |      0% |       3-5 |
| src/glossogen/agent\_skills/\_\_init\_\_.py                                                            |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/agent\_skills/skill\_installation.py                                                     |       39 |        2 |       14 |        2 |     92% |    65, 73 |
| src/glossogen/atif\_export/\_\_init\_\_.py                                                             |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/atif\_export/atif\_models.py                                                             |       17 |        0 |        0 |        0 |    100% |           |
| src/glossogen/atif\_export/atif\_run\_context.py                                                       |       22 |        0 |        2 |        1 |     96% |   42-\>47 |
| src/glossogen/atif\_export/atif\_step\_builder.py                                                      |       51 |        0 |       16 |        0 |    100% |           |
| src/glossogen/atif\_export/atif\_trajectory\_builder.py                                                |      185 |        1 |       76 |        4 |     98% |174, 191-\>163, 229-\>231, 468-\>470 |
| src/glossogen/atif\_export/copied\_context.py                                                          |       60 |        4 |       18 |        4 |     90% |176, 186, 189, 224 |
| src/glossogen/atif\_export/inspect\_log\_builder.py                                                    |       70 |        0 |       16 |        3 |     97% |183-\>185, 185-\>187, 188-\>195 |
| src/glossogen/atif\_export/seed\_history\_steps.py                                                     |       43 |        2 |       24 |        4 |     91% |86, 87-\>106, 104-\>106, 130 |
| src/glossogen/atif\_export/step\_tool\_results.py                                                      |        8 |        1 |        2 |        1 |     80% |        23 |
| src/glossogen/atif\_export/tool\_definition\_reconstruction.py                                         |       29 |        3 |        2 |        0 |     90% |     64-66 |
| src/glossogen/atif\_export/trajectory\_format.py                                                       |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/cli/\_\_init\_\_.py                                                                      |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/cli/analyze\_command.py                                                                  |       57 |        4 |        8 |        1 |     92% |131-132, 150-151 |
| src/glossogen/cli/cli\_entry.py                                                                        |      104 |        5 |        6 |        0 |     95% |201-203, 232-233 |
| src/glossogen/cli/dataset\_export\_command.py                                                          |       62 |        0 |       16 |        0 |    100% |           |
| src/glossogen/cli/derivation\_commands.py                                                              |      165 |       73 |       30 |        0 |     52% |372-384, 393-400, 411-468, 479-516, 608-613, 626-632, 646-724 |
| src/glossogen/cli/evaluate\_command.py                                                                 |       49 |       11 |        2 |        0 |     75% |   125-157 |
| src/glossogen/cli/export\_commands.py                                                                  |      127 |       23 |       30 |        5 |     77% |259, 278, 280, 355, 363, 370-374, 398-420 |
| src/glossogen/cli/frontend\_container.py                                                               |       95 |       37 |       24 |        3 |     58% |86, 104-108, 110, 123, 128-137, 144-148, 221-228, 237-254, 262-268, 273-279 |
| src/glossogen/cli/install\_skill\_command.py                                                           |       18 |        0 |        2 |        0 |    100% |           |
| src/glossogen/cli/label\_description\_commands.py                                                      |       37 |       19 |       10 |        0 |     38% |71-82, 87-93 |
| src/glossogen/cli/local\_run\_selection.py                                                             |       46 |        1 |       14 |        1 |     97% |       144 |
| src/glossogen/cli/prod\_sync\_commands.py                                                              |       51 |       22 |        4 |        0 |     53% |165-173, 182-200, 205-221 |
| src/glossogen/cli/run\_command.py                                                                      |      199 |      103 |       48 |        5 |     46% |154, 160, 169-170, 185, 222-223, 249-250, 254-266, 281-296, 305, 317-326, 334-336, 347-501 |
| src/glossogen/cli/scenario\_authoring\_commands.py                                                     |      152 |        7 |       54 |        5 |     94% |134, 170, 220-222, 330, 332-\>334, 351 |
| src/glossogen/cli/serve\_command.py                                                                    |       41 |        4 |        4 |        2 |     87% |56-57, 96, 109 |
| src/glossogen/cli/subcommand\_parsers.py                                                               |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/cli/transcript\_command.py                                                               |       43 |        1 |       10 |        1 |     96% |        73 |
| src/glossogen/dashboards/\_\_init\_\_.py                                                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/dashboards/dashboard\_models.py                                                          |       46 |        0 |       12 |        0 |    100% |           |
| src/glossogen/dashboards/dashboard\_store.py                                                           |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/dashboards/filesystem\_dashboard\_store.py                                               |       96 |        1 |       18 |        1 |     98% |        84 |
| src/glossogen/dashboards/legacy\_lineage\_translation.py                                               |       42 |        1 |       16 |        1 |     97% |        42 |
| src/glossogen/dashboards/postgres\_dashboard\_store.py                                                 |       68 |       45 |        6 |        0 |     31% |41, 50-51, 68, 72-85, 104-116, 125-130, 139-166, 181-206, 210-216 |
| src/glossogen/dataset\_export/\_\_init\_\_.py                                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/dataset\_export/agent\_conversations.py                                                  |       37 |        0 |        6 |        0 |    100% |           |
| src/glossogen/dataset\_export/dataset\_card.py                                                         |       50 |        0 |       10 |        0 |    100% |           |
| src/glossogen/dataset\_export/dataset\_writer.py                                                       |       68 |        1 |        4 |        1 |     97% |       182 |
| src/glossogen/dataset\_export/raw\_run\_folders.py                                                     |       37 |        0 |        8 |        0 |    100% |           |
| src/glossogen/dataset\_export/runs\_folder\_paths.py                                                   |       15 |        0 |        4 |        0 |    100% |           |
| src/glossogen/db/\_\_init\_\_.py                                                                       |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/db/local\_tenant.py                                                                      |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/db/pool.py                                                                               |       25 |       12 |        6 |        1 |     45% |31, 40-51, 56-59 |
| src/glossogen/db/queries.py                                                                            |      103 |       75 |       14 |        0 |     24% |30-38, 46-54, 69-96, 108-109, 122-133, 150-172, 188-200, 218-235, 258-285, 295-296, 309-310, 322-323, 336, 346, 378-379, 403-404, 422-434, 441-448, 468-489, 502-509 |
| src/glossogen/db/rows.py                                                                               |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/db/run\_registry.py                                                                      |       22 |       11 |        6 |        1 |     43% |37-59, 86-87 |
| src/glossogen/dotenv\_loader.py                                                                        |       11 |        0 |        2 |        0 |    100% |           |
| src/glossogen/engine/\_\_init\_\_.py                                                                   |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/engine/canvas\_link.py                                                                   |       39 |        1 |       14 |        1 |     96% |       100 |
| src/glossogen/engine/drawing\_sender.py                                                                |       59 |        6 |       10 |        2 |     88% |85-93, 144, 148 |
| src/glossogen/engine/fewest\_characters\_winner.py                                                     |        6 |        0 |        2 |        0 |    100% |           |
| src/glossogen/engine/round\_outcome\_log.py                                                            |       22 |        1 |        4 |        0 |     96% |        55 |
| src/glossogen/engine/round\_world.py                                                                   |       43 |        1 |       10 |        1 |     96% |       158 |
| src/glossogen/engine/team\_declaration.py                                                              |       13 |        0 |        2 |        0 |    100% |           |
| src/glossogen/engine/team\_structure.py                                                                |       42 |        0 |       14 |        0 |    100% |           |
| src/glossogen/evaluation/\_\_init\_\_.py                                                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/evaluation\_judge\_settings.py                                                |       12 |        0 |        4 |        0 |    100% |           |
| src/glossogen/evaluation/metric\_core/\_\_init\_\_.py                                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metric\_core/character\_entropy.py                                            |        9 |        1 |        2 |        1 |     82% |        22 |
| src/glossogen/evaluation/metric\_core/drawing\_runs.py                                                 |       10 |        0 |        2 |        0 |    100% |           |
| src/glossogen/evaluation/metric\_core/gzip\_compression.py                                             |       11 |        1 |        2 |        1 |     85% |        34 |
| src/glossogen/evaluation/metric\_core/keyed\_observation\_reader.py                                    |       18 |        3 |        0 |        0 |     83% |     32-34 |
| src/glossogen/evaluation/metric\_core/mean\_and\_std.py                                                |       10 |        1 |        4 |        1 |     86% |        13 |
| src/glossogen/evaluation/metric\_core/metric\_execution\_error.py                                      |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metric\_core/metric\_registry.py                                              |       45 |        0 |        8 |        0 |    100% |           |
| src/glossogen/evaluation/metric\_core/mid\_run\_swap\_overrides.py                                     |       23 |        0 |       12 |        0 |    100% |           |
| src/glossogen/evaluation/metric\_core/optional\_ml\_backend.py                                         |       36 |       12 |       10 |        4 |     61% |54-\>52, 56-58, 79, 92-93, 101-104, 121-122 |
| src/glossogen/evaluation/metric\_core/primary\_channel\_message\_scores.py                             |       53 |        2 |       12 |        1 |     95% |     90-95 |
| src/glossogen/evaluation/metric\_core/primary\_channel\_messages.py                                    |       41 |        0 |       18 |        1 |     98% |   99-\>94 |
| src/glossogen/evaluation/metric\_core/pristine\_text\_index.py                                         |       27 |        1 |       10 |        1 |     95% |        50 |
| src/glossogen/evaluation/metric\_core/resume\_anchors.py                                               |       60 |       13 |       24 |        6 |     73% |84, 105-111, 128, 145, 153, 161, 167 |
| src/glossogen/evaluation/metric\_core/round\_result\_index.py                                          |        7 |        7 |        4 |        0 |      0% |     10-25 |
| src/glossogen/evaluation/metric\_core/sidecar\_reading.py                                              |       52 |        6 |       22 |        5 |     85% |57-59, 62-\>exit, 79, 82-\>81, 92, 97 |
| src/glossogen/evaluation/metrics/\_\_init\_\_.py                                                       |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/communication/\_\_init\_\_.py                                         |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/communication/communication\_feature\_presence\_metric.py             |       88 |       16 |       20 |        7 |     77% |70, 78-83, 86-89, 96, 101, 209, 215, 226-227, 238-252 |
| src/glossogen/evaluation/metrics/communication/communication\_open\_coding\_metric.py                  |       60 |        8 |        8 |        2 |     85% |63, 67-72, 140-142, 155-156 |
| src/glossogen/evaluation/metrics/communication/label\_models.py                                        |       34 |        1 |        0 |        0 |     97% |        26 |
| src/glossogen/evaluation/metrics/communication/round\_view.py                                          |       23 |        0 |        8 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/content\_filter\_refusal\_metric.py                                   |       36 |        7 |        8 |        2 |     70% |67-72, 116 |
| src/glossogen/evaluation/metrics/dialog\_retransmission\_metric.py                                     |       98 |        2 |       24 |        3 |     96% |144-145, 264-\>260, 293-\>295 |
| src/glossogen/evaluation/metrics/english\_ngram/\_\_init\_\_.py                                        |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/english\_ngram/backoff\_ngram\_metric.py                              |       31 |        3 |        4 |        2 |     86% | 65, 69-70 |
| src/glossogen/evaluation/metrics/english\_ngram/backoff\_ngram\_model.py                               |      110 |       41 |       44 |        9 |     57% |102, 117, 121, 128, 144, 146, 150, 174-182, 190, 194, 205-221, 242-257, 267-271 |
| src/glossogen/evaluation/metrics/english\_ngram/english\_ngram\_metric.py                              |       29 |        3 |        4 |        2 |     85% | 60, 64-65 |
| src/glossogen/evaluation/metrics/english\_ngram/english\_ngram\_model.py                               |       73 |       24 |       18 |        1 |     64% |79, 113-121, 131-138, 148-158 |
| src/glossogen/evaluation/metrics/flagged\_round\_judge.py                                              |       29 |        2 |        4 |        1 |     91% |     73-74 |
| src/glossogen/evaluation/metrics/gzip\_compression\_ratio\_metric.py                                   |       28 |        0 |        4 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/language\_repetition\_metric.py                                       |      130 |        5 |       34 |        3 |     95% |143-144, 161-162, 357 |
| src/glossogen/evaluation/metrics/language\_repetition\_sidecar.py                                      |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/language\_strangeness\_metric.py                                      |       30 |        2 |        6 |        2 |     89% |    53, 77 |
| src/glossogen/evaluation/metrics/mcm\_metric.py                                                        |       46 |        2 |        6 |        1 |     94% |     80-85 |
| src/glossogen/evaluation/metrics/mcr\_metric.py                                                        |       51 |        2 |        8 |        1 |     95% |     84-89 |
| src/glossogen/evaluation/metrics/message\_entropy\_metric.py                                           |       28 |        0 |        4 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/neologism\_metric.py                                                  |       30 |        2 |        6 |        2 |     89% |    49, 73 |
| src/glossogen/evaluation/metrics/partner\_identity\_metric.py                                          |       83 |        6 |       12 |        4 |     89% |140, 143-\>145, 183-192, 211, 222 |
| src/glossogen/evaluation/metrics/perplexity\_metric.py                                                 |       38 |        4 |        4 |        2 |     86% |65, 72-73, 109 |
| src/glossogen/evaluation/metrics/probe\_usage\_report.py                                               |       14 |        0 |        2 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/protocol\_agreement/\_\_init\_\_.py                                   |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/protocol\_agreement/cited\_transcript.py                              |       32 |        3 |        8 |        1 |     90% |     64-66 |
| src/glossogen/evaluation/metrics/protocol\_agreement/judge\_output.py                                  |       15 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/protocol\_agreement/protocol\_agreement\_metric.py                    |       63 |        2 |       14 |        1 |     96% |     68-69 |
| src/glossogen/evaluation/metrics/protocol\_explanation\_metric.py                                      |      114 |       28 |       30 |        8 |     67% |139, 184-189, 209-217, 244, 272, 283-290, 303-306, 328-337, 347 |
| src/glossogen/evaluation/metrics/protocol\_learned\_after\_swap\_metric.py                             |       66 |        5 |       16 |        4 |     89% |100, 112-113, 120-126, 166-\>168 |
| src/glossogen/evaluation/metrics/protocol\_probe/\_\_init\_\_.py                                       |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/protocol\_probe/probe\_agent.py                                       |       29 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/protocol\_probe/protocol\_probe\_agent\_pair\_similarity\_metric.py   |       90 |        5 |       24 |        3 |     93% |110, 186-190, 206-211 |
| src/glossogen/evaluation/metrics/protocol\_probe/protocol\_probe\_cutoff\_trajectory\_metric.py        |      121 |       13 |       44 |       10 |     86% |117, 123, 139, 161, 200-204, 209-\>207, 212-216, 284-287, 290, 294-297 |
| src/glossogen/evaluation/metrics/protocol\_probe/protocol\_probe\_metric.py                            |       90 |       12 |       18 |        5 |     84% |98-103, 127-132, 135-140, 167-172, 235-242, 281 |
| src/glossogen/evaluation/metrics/protocol\_probe/protocol\_probe\_replica\_self\_similarity\_metric.py |       74 |        5 |       16 |        4 |     90% |114, 178-182, 191-\>189, 194-198 |
| src/glossogen/evaluation/metrics/protocol\_probe/response\_models.py                                   |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/protocol\_probe/similarity\_core.py                                   |       60 |        7 |       24 |        5 |     86% |52, 58, 61-62, 97, 105, 130 |
| src/glossogen/evaluation/metrics/protocol\_probe/similarity\_observations.py                           |       28 |        3 |        8 |        0 |     92% |     60-62 |
| src/glossogen/evaluation/metrics/round\_ended/\_\_init\_\_.py                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/round\_ended/main\_phase\_ending\_count.py                            |       21 |        0 |        6 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/round\_ended/postmortem\_ended\_timeout\_metric.py                    |       31 |        0 |        6 |        1 |     97% |   56-\>58 |
| src/glossogen/evaluation/metrics/round\_ended/round\_ended\_idle\_metric.py                            |       15 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/round\_ended/round\_ended\_timeout\_metric.py                         |       15 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/round\_ended/round\_ended\_waiting\_metric.py                         |       15 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/round\_ended/trigger\_detection.py                                    |       23 |        0 |       12 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/round\_success\_after\_resume\_metric.py                              |      119 |       25 |       42 |        8 |     73% |93-98, 169, 175-195, 253, 268, 270, 279, 316-318 |
| src/glossogen/evaluation/metrics/round\_success\_metric.py                                             |       33 |        0 |        8 |        0 |    100% |           |
| src/glossogen/evaluation/metrics/shorthand\_codes\_metric.py                                           |       33 |        1 |        8 |        1 |     95% |        84 |
| src/glossogen/evaluation/metrics/slang\_emergence\_metric.py                                           |       30 |        1 |        6 |        1 |     94% |        76 |
| src/glossogen/evaluation/prompts/\_\_init\_\_.py                                                       |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/prompts/prompt\_renderer.py                                                   |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/reports/\_\_init\_\_.py                                                       |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/evaluation/reports/evaluation\_report.py                                                 |       61 |        1 |       14 |        1 |     97% |       160 |
| src/glossogen/evaluation/round\_transcript\_builder.py                                                 |       43 |        5 |       18 |        4 |     82% |78-80, 92-\>94, 95, 98 |
| src/glossogen/evaluation/scenario\_evaluation\_runner.py                                               |       60 |        0 |       18 |        0 |    100% |           |
| src/glossogen/label\_descriptions/\_\_init\_\_.py                                                      |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/label\_descriptions/filesystem\_label\_description\_store.py                             |       44 |        0 |        4 |        0 |    100% |           |
| src/glossogen/label\_descriptions/label\_description\_models.py                                        |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/label\_descriptions/label\_description\_store.py                                         |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/label\_descriptions/postgres\_label\_description\_store.py                               |       22 |       13 |        0 |        0 |     41% |20, 24-36, 40-42, 54-60 |
| src/glossogen/llm/\_\_init\_\_.py                                                                      |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/llm/deferred\_provider.py                                                                |       24 |        0 |        4 |        0 |    100% |           |
| src/glossogen/llm/judge\_cost.py                                                                       |       16 |        0 |        2 |        0 |    100% |           |
| src/glossogen/llm/provider.py                                                                          |       19 |        0 |        0 |        0 |    100% |           |
| src/glossogen/llm/pydantic\_ai\_judge\_provider.py                                                     |       63 |        4 |       18 |        1 |     91% |47-49, 163 |
| src/glossogen/llm/pydantic\_ai\_model\_factory.py                                                      |       71 |        1 |       20 |        1 |     98% |        83 |
| src/glossogen/llm/run\_usage\_projection.py                                                            |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/llm/self\_hosted\_chat\_model.py                                                         |       70 |        2 |       24 |        3 |     95% |77-\>79, 157, 160 |
| src/glossogen/llm/token\_counter.py                                                                    |       46 |        0 |        4 |        0 |    100% |           |
| src/glossogen/model\_catalog/\_\_init\_\_.py                                                           |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/model\_catalog/provider\_catalog.py                                                      |       59 |        6 |        8 |        2 |     88% |224-230, 247 |
| src/glossogen/model\_catalog/self\_hosted\_config.py                                                   |       10 |        0 |        4 |        0 |    100% |           |
| src/glossogen/model\_catalog/token\_pricing.py                                                         |       55 |        2 |       18 |        2 |     95% |  103, 106 |
| src/glossogen/models/\_\_init\_\_.py                                                                   |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/agent\_config.py                                                                  |       13 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/agent\_model\_settings.py                                                         |       25 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/canvas.py                                                                         |       58 |        1 |       12 |        1 |     97% |        51 |
| src/glossogen/models/channel.py                                                                        |        7 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/channel\_visibility.py                                                            |       13 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/communication\_tool\_names.py                                                     |        7 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/compaction\_config.py                                                             |        7 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/elapsed\_time.py                                                                  |        9 |        1 |        4 |        2 |     77% |26-\>25, 28 |
| src/glossogen/models/event.py                                                                          |      136 |        1 |       10 |        2 |     98% |113, 119-\>121 |
| src/glossogen/models/event\_base.py                                                                    |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/glossogen\_build.py                                                               |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/mcp\_responses.py                                                                 |       18 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/message.py                                                                        |       30 |        2 |       10 |        2 |     90% |    57, 61 |
| src/glossogen/models/model\_consumer.py                                                                |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/protocol\_agreement.py                                                            |        9 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/read\_notifications\_schema.py                                                    |       31 |        0 |        4 |        0 |    100% |           |
| src/glossogen/models/round\_end\_trigger.py                                                            |       17 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/runner\_prompts.py                                                                |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/scheduled\_events.py                                                              |       31 |        2 |        8 |        2 |     90% |    47, 72 |
| src/glossogen/models/thinking\_part\_record.py                                                         |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/tool\_call\_key.py                                                                |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/tool\_definition.py                                                               |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/unread\_channel\_messages.py                                                      |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/models/wait\_for.py                                                                      |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/prod\_sync/\_\_init\_\_.py                                                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/prod\_sync/oauth\_client.py                                                              |      174 |      131 |       24 |        0 |     22% |54, 68-72, 77-83, 98-111, 116-118, 125-128, 132-153, 158-169, 183-198, 210-223, 233-239, 244-247, 252-257, 267-342, 347, 360-398, 406-410 |
| src/glossogen/prod\_sync/prod\_metadata\_sync.py                                                       |      168 |       93 |       52 |        2 |     37% |182-187, 209, 218-219, 221-222, 234, 256-267, 281-320, 335-352, 369-389, 398-485 |
| src/glossogen/prod\_sync/prod\_push.py                                                                 |      119 |       52 |       40 |        9 |     52% |90, 93, 96, 98, 101, 110, 187-192, 194, 195-\>177, 196-207, 221-239, 248-301 |
| src/glossogen/prod\_sync/remote\_run\_listing.py                                                       |       20 |        0 |        4 |        0 |    100% |           |
| src/glossogen/run\_analysis/\_\_init\_\_.py                                                            |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_analysis/aggregation.py                                                             |       42 |        0 |       24 |        0 |    100% |           |
| src/glossogen/run\_analysis/analysis\_field\_catalog.py                                                |       61 |        0 |       18 |        0 |    100% |           |
| src/glossogen/run\_analysis/analysis\_grain.py                                                         |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_analysis/analysis\_key\_validation.py                                               |       30 |        0 |       10 |        0 |    100% |           |
| src/glossogen/run\_analysis/analysis\_limits.py                                                        |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_analysis/analysis\_query\_engine.py                                                 |       59 |        1 |       12 |        1 |     97% |        94 |
| src/glossogen/run\_analysis/analysis\_query\_models.py                                                 |       41 |        2 |       16 |        3 |     91% |87, 89-\>91, 92 |
| src/glossogen/run\_analysis/analysis\_result\_models.py                                                |       14 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_analysis/analysis\_run\_record.py                                                   |       31 |        0 |        4 |        0 |    100% |           |
| src/glossogen/run\_analysis/analysis\_spec\_parsing.py                                                 |       39 |        1 |       10 |        1 |     96% |        66 |
| src/glossogen/run\_analysis/analysis\_text\_table.py                                                   |       53 |        0 |       24 |        2 |     97% |46-\>48, 85-\>88 |
| src/glossogen/run\_analysis/dimension\_filter.py                                                       |       59 |        1 |       28 |        1 |     98% |       105 |
| src/glossogen/run\_analysis/measure\_resolution.py                                                     |       24 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_analysis/metric\_inventory.py                                                       |       24 |        0 |       12 |        0 |    100% |           |
| src/glossogen/run\_analysis/observation\_row.py                                                        |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_analysis/observation\_table.py                                                      |      103 |        1 |       46 |        1 |     99% |       196 |
| src/glossogen/run\_config/\_\_init\_\_.py                                                              |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_config/config\_overrides.py                                                         |      100 |        4 |       36 |        1 |     96% |102-104, 190 |
| src/glossogen/run\_config/knobs\_resolution.py                                                         |       26 |        0 |        8 |        0 |    100% |           |
| src/glossogen/run\_config/provider\_credentials.py                                                     |      130 |        1 |       48 |        1 |     99% |       358 |
| src/glossogen/run\_config/run\_config\_validation.py                                                   |       20 |        1 |        4 |        2 |     88% |42-\>61, 44 |
| src/glossogen/run\_derivation/\_\_init\_\_.py                                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_derivation/cross\_run\_replace\_agent.py                                            |       86 |       10 |       16 |        6 |     84% |141, 146, 159, 198, 204, 215, 304-307 |
| src/glossogen/run\_derivation/history\_transfer.py                                                     |       83 |        3 |       26 |        3 |     94% |108, 164, 183 |
| src/glossogen/run\_derivation/replace\_agent.py                                                        |      322 |       23 |      166 |       21 |     91% |225, 240, 289-\>288, 291, 297, 495-\>505, 500, 507, 541, 544, 583, 585, 625, 644, 649, 654, 659, 687, 956, 981, 992, 1084-1087 |
| src/glossogen/run\_derivation/run\_jsonl\_rewriter.py                                                  |       78 |        2 |       28 |        2 |     96% |  101, 184 |
| src/glossogen/run\_derivation/run\_launching.py                                                        |        8 |        2 |        0 |        0 |     75% |     35-36 |
| src/glossogen/run\_export/\_\_init\_\_.py                                                              |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_export/agent\_identity\_columns.py                                                  |       62 |        3 |       24 |        3 |     93% |36, 90, 97 |
| src/glossogen/run\_export/agent\_level\_frame.py                                                       |       46 |        0 |       14 |        0 |    100% |           |
| src/glossogen/run\_export/column\_kinds.py                                                             |       61 |        3 |       26 |        0 |     97% |     96-98 |
| src/glossogen/run\_export/csv\_cell\_text.py                                                           |       51 |        2 |       26 |        2 |     95% |  106, 118 |
| src/glossogen/run\_export/csv\_frame.py                                                                |       11 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_export/csv\_frame\_writer.py                                                        |       24 |        0 |       12 |        0 |    100% |           |
| src/glossogen/run\_export/csv\_row\_encoding.py                                                        |        9 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_export/export\_column\_catalog.py                                                   |       74 |        3 |       26 |        2 |     95% | 81, 95-98 |
| src/glossogen/run\_export/export\_limits.py                                                            |        7 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_export/export\_preview\_models.py                                                   |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_export/export\_request\_models.py                                                   |       34 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_export/export\_run\_record.py                                                       |       23 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_export/frame\_parquet\_writer.py                                                    |      112 |        0 |       50 |        0 |    100% |           |
| src/glossogen/run\_export/knob\_flattening.py                                                          |       30 |        1 |       12 |        1 |     95% |        63 |
| src/glossogen/run\_export/label\_value\_columns.py                                                     |       18 |        1 |        8 |        1 |     92% |        45 |
| src/glossogen/run\_export/lineage\_columns.py                                                          |       38 |        2 |       22 |        2 |     93% |    61, 65 |
| src/glossogen/run\_export/message\_event\_scan.py                                                      |       53 |        2 |       20 |        1 |     93% |   132-133 |
| src/glossogen/run\_export/message\_level\_frame.py                                                     |       46 |        0 |        4 |        0 |    100% |           |
| src/glossogen/run\_export/message\_repetition\_sidecar.py                                              |       25 |        3 |        4 |        0 |     90% |     47-51 |
| src/glossogen/run\_export/metric\_column\_projection.py                                                |       50 |        2 |       20 |        1 |     96% |   130-131 |
| src/glossogen/run\_export/model\_weight\_class.py                                                      |       22 |        0 |       12 |        0 |    100% |           |
| src/glossogen/run\_export/observation\_row\_keys.py                                                    |        8 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_export/parallel\_run\_rows.py                                                       |       52 |        3 |       16 |        3 |     91% |73, 148, 153 |
| src/glossogen/run\_export/parquet\_file\_writer.py                                                     |        7 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_export/report\_digest.py                                                            |       57 |        4 |        8 |        1 |     92% |135-137, 146 |
| src/glossogen/run\_export/round\_context\_frame.py                                                     |       66 |        4 |       12 |        1 |     94% |120-125, 133 |
| src/glossogen/run\_export/round\_level\_frame.py                                                       |       37 |        0 |       12 |        0 |    100% |           |
| src/glossogen/run\_export/run\_context\_columns.py                                                     |       32 |        0 |        8 |        0 |    100% |           |
| src/glossogen/run\_export/run\_counter.py                                                              |       10 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_export/run\_level\_frame.py                                                         |       32 |        0 |        8 |        0 |    100% |           |
| src/glossogen/run\_export/run\_message\_records.py                                                     |       50 |        0 |        8 |        0 |    100% |           |
| src/glossogen/run\_export/run\_metadata\_columns.py                                                    |       11 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_export/run\_selection\_resolution.py                                                |       48 |        0 |       28 |        0 |    100% |           |
| src/glossogen/run\_export/run\_trajectory\_loader.py                                                   |       19 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_export/run\_transcript.py                                                           |      104 |        2 |       48 |        2 |     97% |  204, 207 |
| src/glossogen/run\_export/runs\_zip\_archive.py                                                        |       99 |        0 |       16 |        0 |    100% |           |
| src/glossogen/run\_export/table\_export\_archive.py                                                    |      124 |        0 |       44 |        0 |    100% |           |
| src/glossogen/run\_replay/\_\_init\_\_.py                                                              |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_replay/message\_history\_builder.py                                                 |      286 |       27 |      162 |       20 |     89% |103-105, 145, 147, 203, 222, 253, 288-289, 291, 295, 300, 305-310, 313, 387, 407, 413, 498-\>488, 534, 557-558, 560, 578, 774-\>772, 812-815 |
| src/glossogen/run\_replay/message\_rewind.py                                                           |      147 |       18 |       68 |        4 |     85% |119-120, 213-217, 331, 353-\>346, 427-435, 458, 475-479, 568 |
| src/glossogen/run\_replay/recorded\_run\_spend.py                                                      |       31 |        3 |       18 |        2 |     90% | 55-58, 71 |
| src/glossogen/run\_replay/resume\_context\_writer.py                                                   |       36 |        1 |       16 |        1 |     96% |        74 |
| src/glossogen/run\_replay/resume\_state\_loader.py                                                     |      137 |        2 |       60 |        2 |     98% |  291, 498 |
| src/glossogen/run\_replay/tool\_return\_images.py                                                      |       33 |        2 |       12 |        2 |     91% |    60, 63 |
| src/glossogen/run\_replay/transferred\_history.py                                                      |       59 |        0 |       18 |        0 |    100% |           |
| src/glossogen/run\_storage/\_\_init\_\_.py                                                             |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_storage/archive\_member\_filter.py                                                  |       29 |        1 |       16 |        1 |     96% |        70 |
| src/glossogen/run\_storage/cross\_run\_replace\_manifest.py                                            |       11 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_storage/derivation\_manifest\_reader.py                                             |       60 |        0 |       22 |        0 |    100% |           |
| src/glossogen/run\_storage/derived\_run\_start.py                                                      |       12 |        0 |        4 |        0 |    100% |           |
| src/glossogen/run\_storage/eval\_manifest.py                                                           |       43 |        2 |        8 |        1 |     94% |60-\>exit, 82-83 |
| src/glossogen/run\_storage/evaluation\_score\_reader.py                                                |       47 |        1 |        6 |        1 |     96% |        93 |
| src/glossogen/run\_storage/event\_log\_reader.py                                                       |       64 |        0 |       26 |        2 |     98% |185-\>184, 196-\>195 |
| src/glossogen/run\_storage/event\_parsing.py                                                           |       65 |        0 |       22 |        0 |    100% |           |
| src/glossogen/run\_storage/history\_transfer\_manifest.py                                              |       16 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_storage/jsonl\_lines.py                                                             |       53 |        0 |       22 |        0 |    100% |           |
| src/glossogen/run\_storage/knob\_filter.py                                                             |      132 |        0 |       62 |        0 |    100% |           |
| src/glossogen/run\_storage/manifest\_file\_name.py                                                     |        8 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_storage/protocol\_agreement\_file.py                                                |       20 |        3 |        2 |        0 |     86% |     34-36 |
| src/glossogen/run\_storage/recorded\_token\_ids.py                                                     |       27 |        0 |       12 |        0 |    100% |           |
| src/glossogen/run\_storage/replace\_manifest.py                                                        |       15 |        0 |        2 |        0 |    100% |           |
| src/glossogen/run\_storage/run\_archive.py                                                             |       92 |       19 |       32 |        5 |     74% |56, 64, 123-133, 155, 158, 182-183, 227-228 |
| src/glossogen/run\_storage/run\_bundle.py                                                              |       23 |        0 |        4 |        0 |    100% |           |
| src/glossogen/run\_storage/run\_discovery.py                                                           |      315 |       12 |      102 |       14 |     94% |262-\>265, 293-\>298, 314-\>255, 322, 331-\>327, 337-\>336, 433, 469-470, 623, 741, 1028, 1032, 1056-1057, 1062, 1066 |
| src/glossogen/run\_storage/run\_file\_paths.py                                                         |        9 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_storage/run\_identity.py                                                            |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_storage/run\_labels\_file.py                                                        |       30 |        0 |       10 |        0 |    100% |           |
| src/glossogen/run\_storage/run\_lineage.py                                                             |       16 |        0 |        4 |        0 |    100% |           |
| src/glossogen/run\_storage/run\_model\_spend.py                                                        |       50 |        2 |       20 |        2 |     94% |    43, 86 |
| src/glossogen/run\_storage/run\_summary\_models.py                                                     |       17 |        0 |        0 |        0 |    100% |           |
| src/glossogen/run\_storage/stream\_manifest.py                                                         |       36 |        2 |        6 |        0 |     95% |     72-73 |
| src/glossogen/runners/\_\_init\_\_.py                                                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/runners/agent\_run\_retry.py                                                             |       18 |        1 |        4 |        2 |     86% |24, 27-\>29 |
| src/glossogen/runners/agent\_tools.py                                                                  |       77 |        4 |       12 |        2 |     93% |151-157, 162, 200, 210-\>212 |
| src/glossogen/runners/closing\_prompt.py                                                               |       13 |        0 |        0 |        0 |    100% |           |
| src/glossogen/runners/history\_cleanup\_processor.py                                                   |      153 |        7 |       64 |        9 |     93% |84, 97, 121, 123-\>119, 144, 164, 166, 224, 265-\>261 |
| src/glossogen/runners/open\_model\_anti\_corruption\_layer.py                                          |       42 |        3 |       12 |        3 |     89% |52, 66, 79 |
| src/glossogen/runners/pydantic\_ai\_banner.py                                                          |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/runners/pydantic\_ai\_runner.py                                                          |      457 |       38 |      152 |       25 |     88% |104-105, 196, 201, 205, 282, 286, 326-\>325, 329-335, 397, 475-484, 531, 561, 586-587, 821-822, 994-995, 1061-1064, 1213-\>exit, 1229-\>1232, 1233, 1234-\>1243, 1238, 1243-\>1245, 1245-\>exit, 1250, 1251-\>exit, 1258, 1308-\>exit |
| src/glossogen/runners/read\_notifications\_tool.py                                                     |       61 |        2 |       10 |        3 |     93% |64-\>63, 67, 137 |
| src/glossogen/runners/token\_id\_log.py                                                                |       19 |        0 |        4 |        0 |    100% |           |
| src/glossogen/runtime/\_\_init\_\_.py                                                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/runtime/agent\_run\_result.py                                                            |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/runtime/agent\_runner.py                                                                 |        7 |        0 |        0 |        0 |    100% |           |
| src/glossogen/runtime/agent\_session.py                                                                |       61 |        0 |        6 |        0 |    100% |           |
| src/glossogen/runtime/agent\_swap.py                                                                   |       96 |       19 |       10 |        3 |     79% |83, 86, 208-226, 262, 295-296 |
| src/glossogen/runtime/agent\_tool\_specs.py                                                            |       28 |        0 |       10 |        0 |    100% |           |
| src/glossogen/runtime/autonomous\_supervisor.py                                                        |      223 |       20 |       64 |        7 |     90% |122, 128, 172-177, 188-192, 239, 255, 263-264, 281, 376-\>368, 466-\>464, 552-555, 580-581 |
| src/glossogen/runtime/canvas\_rendering.py                                                             |       29 |        0 |        6 |        0 |    100% |           |
| src/glossogen/runtime/channel\_message\_views.py                                                       |       19 |        0 |        4 |        0 |    100% |           |
| src/glossogen/runtime/channel\_router.py                                                               |       98 |        1 |       34 |        1 |     98% |        89 |
| src/glossogen/runtime/communication\_tools.py                                                          |       27 |        2 |        4 |        2 |     87% |    37, 86 |
| src/glossogen/runtime/event\_bus.py                                                                    |       30 |        8 |        6 |        2 |     72% |38-41, 44-45, 62-\>exit, 68-69 |
| src/glossogen/runtime/event\_logger.py                                                                 |       45 |        0 |       10 |        1 |     98% |104-\>exit |
| src/glossogen/runtime/game\_clock.py                                                                   |      170 |        5 |       56 |        4 |     96% |66, 71, 141, 201-\>207, 254-\>259, 314-318 |
| src/glossogen/runtime/glossogen\_build\_reader.py                                                      |       58 |        1 |       12 |        1 |     97% |        83 |
| src/glossogen/runtime/logging\_format.py                                                               |       21 |       10 |        2 |        0 |     48% |23-33, 45-46, 50-56 |
| src/glossogen/runtime/port\_allocator.py                                                               |        6 |        4 |        0 |        0 |     33% |     13-16 |
| src/glossogen/runtime/scheduler.py                                                                     |       31 |        0 |       10 |        0 |    100% |           |
| src/glossogen/runtime/session\_notification\_inbox.py                                                  |       26 |        1 |        8 |        1 |     94% |        41 |
| src/glossogen/runtime/simulation\_server.py                                                            |       69 |       44 |        6 |        0 |     33% |48-81, 88-98, 103-106, 111-115, 129-155, 163-167 |
| src/glossogen/runtime/simulation\_state.py                                                             |      271 |       13 |       78 |        7 |     94% |211, 266, 273, 402, 436, 475-488, 607, 693 |
| src/glossogen/runtime/streaming\_event.py                                                              |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/runtime/virtual\_clock.py                                                                |      187 |        6 |       52 |        7 |     95% |158-\>160, 163, 181, 189, 213, 224, 227 |
| src/glossogen/runtime/wait\_registry.py                                                                |      126 |        2 |       40 |        3 |     97% |194, 233-\>235, 243 |
| src/glossogen/runtime/world\_context.py                                                                |       55 |        3 |       12 |        3 |     91% |56, 82, 123 |
| src/glossogen/scenario\_authoring/\_\_init\_\_.py                                                      |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_authoring/scaffold\_templates/knobs\_default.json.jinja                        |        1 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_authoring/scaffold\_templates/package\_init.py.jinja                           |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_authoring/scaffold\_templates/test\_scenario.py.jinja                          |       18 |       15 |        0 |        0 |     17% |     22-78 |
| src/glossogen/scenario\_authoring/scenario\_conformance.py                                             |      358 |       45 |      164 |       32 |     85% |82, 116-118, 187-189, 193, 196, 203, 206, 209, 223, 238, 240, 248, 265, 279, 287, 290, 303, 310, 428, 437, 452, 459, 481-487, 509-515, 528, 541, 558, 611, 615, 621, 639-\>641, 703, 721-722, 724, 727, 737, 740 |
| src/glossogen/scenario\_authoring/scenario\_package\_checks.py                                         |      127 |       16 |       64 |       16 |     82% |95, 105, 162, 165, 168-\>175, 171, 174, 218-219, 232, 251, 252-\>249, 254, 263-\>265, 268-270, 273, 288 |
| src/glossogen/scenario\_authoring/scenario\_scaffold.py                                                |       67 |        5 |       22 |        1 |     89% |     95-99 |
| src/glossogen/scenario\_authoring/scenario\_target.py                                                  |       24 |        0 |        8 |        0 |    100% |           |
| src/glossogen/scenario\_contract/\_\_init\_\_.py                                                       |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/activity\_notification.py                                             |       18 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/base\_knobs.py                                                        |       53 |        1 |       12 |        1 |     97% |       161 |
| src/glossogen/scenario\_contract/catalog.py                                                            |      222 |       10 |       82 |        7 |     94% |201-\>200, 343-344, 359, 437, 472-474, 502, 568, 574 |
| src/glossogen/scenario\_contract/channel\_noise.py                                                     |       20 |        3 |        6 |        1 |     85% | 61, 67-68 |
| src/glossogen/scenario\_contract/communication\_round\_view.py                                         |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/event\_types.py                                                       |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/keyed\_observation.py                                                 |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/loader.py                                                             |       10 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/measurement.py                                                        |       33 |        0 |       12 |        0 |    100% |           |
| src/glossogen/scenario\_contract/metric\_protocol.py                                                   |       14 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/metric\_run\_options.py                                               |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/notification\_delivery.py                                             |       33 |        0 |        6 |        0 |    100% |           |
| src/glossogen/scenario\_contract/parked\_wait.py                                                       |       13 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/path\_loader.py                                                       |       41 |        4 |        8 |        1 |     90% | 92, 95-97 |
| src/glossogen/scenario\_contract/platform\_runner\_prompts.py                                          |       41 |        0 |        6 |        0 |    100% |           |
| src/glossogen/scenario\_contract/primary\_channel\_resolution.py                                       |       30 |        0 |        8 |        0 |    100% |           |
| src/glossogen/scenario\_contract/protocol.py                                                           |       15 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/protocol\_boundary.py                                                 |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/protocol\_explanation\_config.py                                      |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/protocol\_probe\_config.py                                            |        9 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/recorded\_scenario\_rebuild.py                                        |       57 |        8 |       14 |        2 |     86% |60-62, 72, 101, 153-158 |
| src/glossogen/scenario\_contract/registration.py                                                       |       47 |        3 |       12 |        3 |     90% |42, 92, 120 |
| src/glossogen/scenario\_contract/run\_detail\_extension.py                                             |       24 |        0 |        8 |        0 |    100% |           |
| src/glossogen/scenario\_contract/run\_detail\_types.py                                                 |        7 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/scenario\_base.py                                                     |      251 |        7 |       34 |        5 |     96% |197, 318, 332, 360, 583, 825, 897 |
| src/glossogen/scenario\_contract/scenario\_name.py                                                     |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/scenario\_source\_kinds.py                                            |      224 |       22 |       82 |        5 |     91% |92-94, 126-128, 304-305, 321-323, 337, 356-358, 373, 382, 443-445, 529-530 |
| src/glossogen/scenario\_contract/scenario\_sources.py                                                  |      118 |        8 |       40 |        2 |     94% |223-225, 262, 338-340, 354 |
| src/glossogen/scenario\_contract/scenario\_tool.py                                                     |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenario\_contract/scenario\_world.py                                                    |       46 |        2 |        2 |        0 |     96% |   178-179 |
| src/glossogen/scenario\_contract/scored\_channels.py                                                   |       13 |        0 |        6 |        0 |    100% |           |
| src/glossogen/scenario\_contract/team\_metric\_name.py                                                 |        4 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/\_\_init\_\_.py                                                                |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/\_\_init\_\_.py                                      |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/case\_event\_conversion.py                           |       17 |        0 |        4 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/case\_rendering.py                                   |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/container\_attributes.py                             |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/evaluation/\_\_init\_\_.py                           |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/evaluation/build\_communication\_rounds.py           |       33 |       22 |        6 |        0 |     28% |44, 49-50, 55-76 |
| src/glossogen/scenarios/container\_yard\_stacking/events.py                                            |       12 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/ids.py                                               |       50 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/injection\_rendering.py                              |       47 |       13 |       22 |        6 |     64% |39, 43, 75, 93, 104, 110-114, 121-123 |
| src/glossogen/scenarios/container\_yard\_stacking/judging.py                                           |       70 |       22 |       28 |        5 |     60% |42-44, 83, 114-118, 188, 192, 198-200, 205-212 |
| src/glossogen/scenarios/container\_yard\_stacking/knobs.py                                             |       53 |       19 |       28 |        8 |     52% |61, 63, 69, 71, 78, 88-95, 100, 102-114 |
| src/glossogen/scenarios/container\_yard\_stacking/outcome\_reconstruction.py                           |       58 |       46 |       30 |        0 |     14% |40-62, 77-79, 90-120 |
| src/glossogen/scenarios/container\_yard\_stacking/run\_detail\_extension.py                            |       31 |       11 |        6 |        0 |     54% |76-78, 85-92 |
| src/glossogen/scenarios/container\_yard\_stacking/scenario.py                                          |      189 |       26 |       56 |       13 |     80% |127, 141, 235, 251, 261, 275, 285, 305, 331, 340, 347, 374-387, 400, 423-425 |
| src/glossogen/scenarios/container\_yard\_stacking/team\_declaration.py                                 |       25 |        1 |        6 |        1 |     94% |       173 |
| src/glossogen/scenarios/container\_yard\_stacking/team\_routing.py                                     |       40 |        0 |       20 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/tools.py                                             |       33 |        8 |       12 |        5 |     67% |38, 44, 52-\>67, 91-98, 100 |
| src/glossogen/scenarios/container\_yard\_stacking/world.py                                             |      155 |       26 |       54 |       16 |     79% |103, 108, 125, 130, 138, 149, 158, 180, 190, 209, 220, 239-\>244, 240-\>244, 269, 287, 291-294, 300, 306, 313-320, 324-325, 334, 337, 343 |
| src/glossogen/scenarios/container\_yard\_stacking/world\_state.py                                      |       15 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/container\_yard\_stacking/yard\_cases.py                                       |       45 |        1 |       10 |        1 |     96% |        68 |
| src/glossogen/scenarios/deception\_game/\_\_init\_\_.py                                                |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/answer\_judge.py                                               |       17 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/evaluation/\_\_init\_\_.py                                     |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/evaluation/false\_statement\_metric.py                         |       71 |        0 |       14 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/evaluation/guesser\_deceived\_metric.py                        |       29 |        0 |        4 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/evaluation/plan\_leaked\_metric.py                             |       31 |        0 |        6 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/evaluation/statement\_judge.py                                 |       31 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/events.py                                                      |       11 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/ids.py                                                         |       24 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/knobs.py                                                       |       17 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/leak\_judge.py                                                 |       23 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/object\_bank.py                                                |        9 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/round\_plan.py                                                 |       10 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/scenario.py                                                    |      183 |       16 |       36 |        4 |     90% |290-292, 309, 325-339, 377, 382-\>384, 409-412, 416-421 |
| src/glossogen/scenarios/deception\_game/team\_declaration.py                                           |       17 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/deception\_game/world.py                                                       |      101 |        5 |       26 |        5 |     92% |83, 143, 152, 161-\>exit, 177, 182 |
| src/glossogen/scenarios/drive\_module\_repair/\_\_init\_\_.py                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/drive\_module\_repair/case\_event\_conversion.py                               |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/drive\_module\_repair/drive\_module\_cases.py                                  |       84 |        9 |       16 |        1 |     82% |121-124, 128-131, 428 |
| src/glossogen/scenarios/drive\_module\_repair/evaluation/\_\_init\_\_.py                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/drive\_module\_repair/evaluation/build\_communication\_rounds.py               |       21 |       11 |        0 |        0 |     48% |44-46, 54-72 |
| src/glossogen/scenarios/drive\_module\_repair/events.py                                                |       12 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/drive\_module\_repair/ids.py                                                   |       24 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/drive\_module\_repair/injection\_rendering.py                                  |       18 |        3 |        6 |        3 |     75% |39, 49, 67 |
| src/glossogen/scenarios/drive\_module\_repair/knobs.py                                                 |       24 |        4 |        8 |        4 |     75% |74, 76, 81, 83 |
| src/glossogen/scenarios/drive\_module\_repair/replacement\_judge.py                                    |       21 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/drive\_module\_repair/run\_detail\_extension.py                                |       22 |        1 |        0 |        0 |     95% |       108 |
| src/glossogen/scenarios/drive\_module\_repair/scenario.py                                              |      138 |        7 |       24 |        6 |     92% |224, 236, 238, 246, 248, 250, 342 |
| src/glossogen/scenarios/drive\_module\_repair/team\_declaration.py                                     |       13 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/drive\_module\_repair/tools.py                                                 |       30 |        5 |       14 |        6 |     75% |38, 40, 45, 47, 50, 59-\>72 |
| src/glossogen/scenarios/drive\_module\_repair/world.py                                                 |      178 |       64 |       68 |       19 |     57% |62-66, 71-73, 105, 121, 123, 130, 145, 149-153, 156-157, 173-180, 203-234, 267, 275, 292, 302, 306, 323, 331, 337, 344, 350-357, 361-362, 371, 373 |
| src/glossogen/scenarios/drive\_module\_repair/world\_state.py                                          |        2 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/\_\_init\_\_.py                             |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/events.py                                   |       12 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/hospital\_cases.py                          |       70 |        1 |       18 |        3 |     95% |195-\>191, 245-\>244, 273 |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/ids.py                                      |       32 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/knobs.py                                    |       30 |        8 |       16 |        8 |     65% |49, 51, 55, 59, 64, 74, 80, 90 |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/scenario.py                                 |      226 |       52 |       94 |       27 |     70% |249, 266, 274, 286, 299, 306, 328, 332, 334, 339-342, 354, 387, 389, 395, 405, 410, 415, 429-\>441, 458, 472, 474, 480, 489, 494, 508, 510-\>521, 539, 579-619 |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/team\_declaration.py                        |       11 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/hospital\_bed\_assignment\_privacy/world.py                                    |      130 |       19 |       44 |       11 |     80% |114, 129, 178, 183, 188, 195, 199-217, 231, 236, 239, 292, 309-\>311, 314, 316 |
| src/glossogen/scenarios/move\_a\_box/\_\_init\_\_.py                                                   |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/move\_a\_box/clock\_charge.py                                                  |       13 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/move\_a\_box/clock\_lanes.py                                                   |      164 |        6 |       50 |       10 |     93% |269-\>271, 315, 340, 383-\>382, 389, 396, 401, 408, 432-\>439, 433-\>432 |
| src/glossogen/scenarios/move\_a\_box/depot.py                                                          |      341 |        9 |      158 |        9 |     96% |181, 258, 421, 786, 863, 869, 999, 1187, 1201 |
| src/glossogen/scenarios/move\_a\_box/evaluation/\_\_init\_\_.py                                        |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/move\_a\_box/evaluation/bay\_match\_metric.py                                  |       68 |        1 |       30 |        2 |     97% |140-\>139, 142 |
| src/glossogen/scenarios/move\_a\_box/evaluation/thermal\_excess\_metric.py                             |       49 |        0 |       16 |        0 |    100% |           |
| src/glossogen/scenarios/move\_a\_box/events.py                                                         |       38 |        1 |        4 |        1 |     95% |        85 |
| src/glossogen/scenarios/move\_a\_box/ids.py                                                            |      103 |        1 |        6 |        1 |     98% |        18 |
| src/glossogen/scenarios/move\_a\_box/knobs.py                                                          |      136 |        6 |       88 |        6 |     95% |233, 235, 285, 287, 291, 297 |
| src/glossogen/scenarios/move\_a\_box/planned\_action.py                                                |       30 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/move\_a\_box/run\_detail\_extension.py                                         |      115 |        2 |       46 |        6 |     95% |206-\>205, 208, 290-\>293, 319, 365-\>367, 386-\>389 |
| src/glossogen/scenarios/move\_a\_box/scenario.py                                                       |      749 |       41 |      270 |       24 |     93% |188, 195, 456, 549-550, 671, 677, 732, 758-759, 1010, 1011-\>1014, 1039, 1175, 1180, 1183, 1186, 1209, 1218, 1221, 1224, 1240-1250, 1291, 1297, 1315-1318, 1328-\>1337, 1339, 1375, 1436, 1477, 1516, 1553, 1573, 1731, 1754, 1792-1793, 1802, 1997, 2057 |
| src/glossogen/scenarios/move\_a\_box/wake\_package.py                                                  |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/move\_a\_box/world.py                                                          |      209 |       14 |       60 |       14 |     90% |151, 185, 239, 246, 275, 284, 299, 323, 339, 380, 386, 401, 408, 450 |
| src/glossogen/scenarios/orbital\_anomaly/\_\_init\_\_.py                                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/orbital\_anomaly/actuation\_judge.py                                           |       16 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/orbital\_anomaly/events.py                                                     |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/orbital\_anomaly/ids.py                                                        |       25 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/orbital\_anomaly/injection\_rendering.py                                       |       22 |        3 |        8 |        3 |     80% |37, 55, 73 |
| src/glossogen/scenarios/orbital\_anomaly/knobs.py                                                      |       18 |        4 |        8 |        4 |     69% |50, 52, 58, 60 |
| src/glossogen/scenarios/orbital\_anomaly/orbital\_anomaly\_cases.py                                    |       44 |        1 |        6 |        1 |     96% |       419 |
| src/glossogen/scenarios/orbital\_anomaly/run\_detail\_extension.py                                     |       21 |        1 |        0 |        0 |     95% |        85 |
| src/glossogen/scenarios/orbital\_anomaly/scenario.py                                                   |      123 |        5 |       26 |        5 |     93% |196, 208, 218, 222, 240 |
| src/glossogen/scenarios/orbital\_anomaly/team\_declaration.py                                          |       11 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/orbital\_anomaly/tools.py                                                      |       32 |        6 |       16 |        7 |     73% |35, 37, 39, 41, 44, 53-\>64, 73 |
| src/glossogen/scenarios/orbital\_anomaly/world.py                                                      |      103 |       21 |       36 |       14 |     75% |82, 92, 94, 113, 122-132, 149, 151, 153, 159, 165, 171-178, 180, 184-185, 201, 236 |
| src/glossogen/scenarios/prisoners\_dilemma/\_\_init\_\_.py                                             |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/prisoners\_dilemma/events.py                                                   |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/prisoners\_dilemma/ids.py                                                      |       13 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/prisoners\_dilemma/knobs.py                                                    |       16 |        2 |        4 |        2 |     80% |    43, 48 |
| src/glossogen/scenarios/prisoners\_dilemma/scenario.py                                                 |      102 |        2 |       16 |        2 |     97% |  148, 220 |
| src/glossogen/scenarios/prisoners\_dilemma/tools.py                                                    |       25 |        3 |        4 |        1 |     86% | 30, 35-36 |
| src/glossogen/scenarios/prisoners\_dilemma/world.py                                                    |       59 |        2 |       12 |        2 |     94% |   85, 145 |
| src/glossogen/scenarios/satellite\_contact\_window/\_\_init\_\_.py                                     |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/satellite\_contact\_window/cases.py                                            |       67 |        1 |       10 |        1 |     97% |       352 |
| src/glossogen/scenarios/satellite\_contact\_window/command\_judge.py                                   |       33 |        1 |        4 |        1 |     95% |        45 |
| src/glossogen/scenarios/satellite\_contact\_window/evaluation/\_\_init\_\_.py                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/satellite\_contact\_window/events.py                                           |       21 |        2 |        4 |        2 |     84% |    62, 66 |
| src/glossogen/scenarios/satellite\_contact\_window/ids.py                                              |       25 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/satellite\_contact\_window/knobs.py                                            |       23 |        4 |        8 |        4 |     74% |51, 59, 65, 67 |
| src/glossogen/scenarios/satellite\_contact\_window/scenario.py                                         |      190 |       21 |       66 |       19 |     84% |193, 200, 216, 232, 246, 256, 272, 283, 295, 299, 309, 313-316, 319, 323, 428, 433, 435, 438, 518 |
| src/glossogen/scenarios/satellite\_contact\_window/team\_declaration.py                                |       13 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/satellite\_contact\_window/world.py                                            |      121 |       18 |       34 |       13 |     80% |91, 116, 153-161, 174, 184, 204, 246, 248, 253, 259, 266-275, 277, 281-282, 298, 302 |
| src/glossogen/scenarios/signal\_game/\_\_init\_\_.py                                                   |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/board.py                                                          |       73 |        0 |       18 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/evaluation/\_\_init\_\_.py                                        |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/evaluation/build\_communication\_rounds.py                        |       37 |        3 |       20 |        3 |     89% |82, 84, 87 |
| src/glossogen/scenarios/signal\_game/evaluation/excess\_moves\_metric.py                               |       44 |        0 |       12 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/evaluation/longest\_streak\_metric.py                             |       33 |        0 |        8 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/evaluation/monitor\_read\_metric.py                               |       22 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/events.py                                                         |       30 |        1 |        4 |        1 |     94% |        41 |
| src/glossogen/scenarios/signal\_game/ids.py                                                            |       34 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/knobs.py                                                          |       83 |        0 |       32 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/monitor.py                                                        |       94 |        0 |       26 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/monitor\_reread.py                                                |       36 |        0 |        6 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/run\_detail\_extension.py                                         |      132 |        2 |       52 |        4 |     97% |150, 158, 331-\>333, 333-\>335 |
| src/glossogen/scenarios/signal\_game/scenario.py                                                       |      327 |       13 |       84 |       11 |     94% |190, 414-415, 494, 496, 551, 587, 589, 663, 858, 895, 900, 905 |
| src/glossogen/scenarios/signal\_game/scripts/\_\_init\_\_.py                                           |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/scripts/reread\_monitor.py                                        |       80 |       14 |       14 |        2 |     81% |95, 191-210, 214 |
| src/glossogen/scenarios/signal\_game/wake\_package.py                                                  |        3 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/word\_list.py                                                     |        1 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/signal\_game/world.py                                                          |       95 |        6 |       16 |        6 |     89% |97, 131, 145, 158, 183, 196 |
| src/glossogen/scenarios/spillway\_release/\_\_init\_\_.py                                              |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spillway\_release/case\_event\_conversion.py                                   |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spillway\_release/events.py                                                    |       12 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spillway\_release/ids.py                                                       |       25 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spillway\_release/injection\_rendering.py                                      |       28 |        3 |       12 |        3 |     85% |64, 77, 95 |
| src/glossogen/scenarios/spillway\_release/knobs.py                                                     |       31 |        7 |       14 |        7 |     69% |60, 69, 71, 79, 85, 90, 92 |
| src/glossogen/scenarios/spillway\_release/scenario.py                                                  |      116 |        3 |       20 |        3 |     96% |203, 215, 246 |
| src/glossogen/scenarios/spillway\_release/spillway\_cases.py                                           |       85 |        6 |       26 |        4 |     91% |69-70, 77, 204-205, 258 |
| src/glossogen/scenarios/spillway\_release/team\_declaration.py                                         |       13 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/spillway\_release/tools.py                                                     |       70 |       20 |       38 |       18 |     63% |40, 43, 57, 59, 62, 64, 66, 69-71, 82-\>94, 103, 105, 108, 111-\>120, 124-134, 142, 146, 149, 152-\>159 |
| src/glossogen/scenarios/spillway\_release/world.py                                                     |      107 |       14 |       28 |       10 |     82% |72, 91, 120, 128, 143, 155, 172, 186, 193, 199-206, 210-211, 220 |
| src/glossogen/scenarios/spillway\_release/world\_state.py                                              |       41 |        4 |       16 |        4 |     86% |61, 63, 73, 80 |
| src/glossogen/scenarios/spot\_the\_difference/\_\_init\_\_.py                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/case\_event\_conversion.py                               |       13 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/difference\_judge.py                                     |       40 |        5 |        4 |        1 |     86% |     82-86 |
| src/glossogen/scenarios/spot\_the\_difference/evaluation/\_\_init\_\_.py                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/evaluation/build\_communication\_rounds.py               |       26 |       15 |        6 |        0 |     34% |39, 44, 49-61 |
| src/glossogen/scenarios/spot\_the\_difference/events.py                                                |        9 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/ids.py                                                   |       44 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/injection\_rendering.py                                  |       23 |        3 |        8 |        3 |     81% |39, 60, 80 |
| src/glossogen/scenarios/spot\_the\_difference/knobs.py                                                 |       74 |       15 |       36 |       15 |     73% |94, 96, 102, 106, 114, 116, 122, 126, 134, 137, 146, 170, 179, 183, 190 |
| src/glossogen/scenarios/spot\_the\_difference/outcome\_reconstruction.py                               |       62 |       52 |       30 |        0 |     11% |43-99, 116-152 |
| src/glossogen/scenarios/spot\_the\_difference/run\_detail\_extension.py                                |       44 |       10 |       14 |        3 |     71% |79, 105, 112-119, 136-140 |
| src/glossogen/scenarios/spot\_the\_difference/scenario.py                                              |      181 |        9 |       52 |        8 |     93% |252, 269, 271, 282, 291, 313, 455, 461, 467 |
| src/glossogen/scenarios/spot\_the\_difference/scene\_generation.py                                     |      221 |        5 |       56 |        4 |     97% |195, 363, 399, 450-455 |
| src/glossogen/scenarios/spot\_the\_difference/scripts/\_\_init\_\_.py                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/scripts/check\_scene\_generation.py                      |       70 |       70 |       24 |        0 |      0% |    14-142 |
| src/glossogen/scenarios/spot\_the\_difference/team\_declaration.py                                     |       27 |        0 |        8 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/team\_routing.py                                         |       38 |        0 |       20 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_difference/tools.py                                                 |       62 |        8 |       24 |        8 |     81% |47, 49, 52, 55, 58, 62, 117, 169 |
| src/glossogen/scenarios/spot\_the\_difference/world.py                                                 |      187 |       25 |       68 |       15 |     83% |102, 107, 125, 221, 233, 248, 276, 298, 303, 312, 319, 326, 330-346, 379, 389, 394, 403, 410, 418 |
| src/glossogen/scenarios/spot\_the\_difference/world\_state.py                                          |       57 |        1 |       10 |        2 |     96% |92, 175-\>177 |
| src/glossogen/scenarios/spot\_the\_intersection/\_\_init\_\_.py                                        |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/board\_certification.py                                |      141 |        1 |       42 |        1 |     99% |       298 |
| src/glossogen/scenarios/spot\_the\_intersection/board\_generation.py                                   |      142 |        2 |       40 |        2 |     98% |  263, 314 |
| src/glossogen/scenarios/spot\_the\_intersection/board\_model.py                                        |       19 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/board\_rendering.py                                    |       27 |        0 |       10 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/discussion\_phase.py                                   |       49 |        1 |       12 |        1 |     97% |       112 |
| src/glossogen/scenarios/spot\_the\_intersection/evaluation/\_\_init\_\_.py                             |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/evaluation/build\_communication\_rounds.py             |       25 |        0 |        6 |        1 |     97% |   63-\>70 |
| src/glossogen/scenarios/spot\_the\_intersection/evaluation/busiest\_member\_share\_metric.py           |       49 |        1 |       14 |        1 |     97% |        92 |
| src/glossogen/scenarios/spot\_the\_intersection/evaluation/message\_routes\_metric.py                  |       49 |        1 |       16 |        1 |     97% |       102 |
| src/glossogen/scenarios/spot\_the\_intersection/evaluation/team\_traffic.py                            |       19 |        2 |        6 |        2 |     84% |    24, 30 |
| src/glossogen/scenarios/spot\_the\_intersection/events.py                                              |       10 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/ids.py                                                 |       27 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/injection\_rendering.py                                |       23 |        2 |        6 |        2 |     86% |  100, 104 |
| src/glossogen/scenarios/spot\_the\_intersection/knobs.py                                               |      105 |        7 |       42 |        7 |     90% |120, 122, 127, 129, 135, 173, 277 |
| src/glossogen/scenarios/spot\_the\_intersection/messaging.py                                           |       18 |        0 |        4 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/metered\_messages.py                                   |       21 |        0 |       10 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/outcome\_reconstruction.py                             |       64 |        2 |       24 |        2 |     95% |  112, 115 |
| src/glossogen/scenarios/spot\_the\_intersection/partner\_channels.py                                   |       27 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/postmortem\_modes.py                                   |       21 |        0 |        4 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/recorded\_board\_audit.py                              |       71 |        0 |       22 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/round\_event\_conversion.py                            |       18 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/run\_detail\_extension.py                              |       45 |        1 |        8 |        1 |     96% |       127 |
| src/glossogen/scenarios/spot\_the\_intersection/scenario.py                                            |      285 |        8 |       86 |        8 |     96% |153, 364, 383, 418, 433, 452, 649, 745 |
| src/glossogen/scenarios/spot\_the\_intersection/scripts/\_\_init\_\_.py                                |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/scripts/audit\_recorded\_boards.py                     |       36 |       36 |       12 |        0 |      0% |     15-66 |
| src/glossogen/scenarios/spot\_the\_intersection/scripts/certify\_boards.py                             |       89 |       89 |       32 |        0 |      0% |    20-207 |
| src/glossogen/scenarios/spot\_the\_intersection/seats.py                                               |       46 |        1 |       16 |        1 |     97% |       100 |
| src/glossogen/scenarios/spot\_the\_intersection/single\_board\_guessers.py                             |       75 |        1 |       10 |        1 |     98% |        58 |
| src/glossogen/scenarios/spot\_the\_intersection/team\_declaration.py                                   |       23 |        0 |        6 |        0 |    100% |           |
| src/glossogen/scenarios/spot\_the\_intersection/tools.py                                               |       41 |        5 |       18 |        5 |     83% |54, 56, 58, 63, 109 |
| src/glossogen/scenarios/spot\_the\_intersection/world.py                                               |      201 |       16 |       72 |       10 |     88% |156, 196, 223, 265-266, 269-275, 294, 298, 375-\>exit, 387, 438-443 |
| src/glossogen/scenarios/spot\_the\_intersection/world\_state.py                                        |      115 |        3 |       42 |        3 |     96% |52, 318, 349 |
| src/glossogen/scenarios/textcraft\_shared\_workspace/\_\_init\_\_.py                                   |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/textcraft\_shared\_workspace/events.py                                         |       22 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/textcraft\_shared\_workspace/knobs.py                                          |       41 |        3 |       16 |        3 |     89% |76, 78, 95 |
| src/glossogen/scenarios/textcraft\_shared\_workspace/recipe\_dealing.py                                |       16 |        1 |        6 |        1 |     91% |        16 |
| src/glossogen/scenarios/textcraft\_shared\_workspace/round\_vocabulary.py                              |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/textcraft\_shared\_workspace/scenario.py                                       |      375 |       15 |      124 |       19 |     93% |160, 260, 269, 286, 290-\>exit, 316-317, 392, 410, 472, 597-\>601, 602-\>604, 625-\>631, 722, 726, 734-\>736, 750-\>759, 816, 852, 892, 907 |
| src/glossogen/scenarios/textcraft\_shared\_workspace/scripts/\_\_init\_\_.py                           |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/textcraft\_shared\_workspace/scripts/write\_task\_manifest.py                  |       22 |       22 |        2 |        0 |      0% |     13-57 |
| src/glossogen/scenarios/textcraft\_shared\_workspace/state.py                                          |      130 |        3 |       36 |        3 |     96% |91, 186, 210 |
| src/glossogen/scenarios/textcraft\_shared\_workspace/tasks.py                                          |      126 |       14 |       66 |       14 |     85% |32, 34, 79, 82, 85, 87, 89, 92, 101, 132, 134, 136, 138, 144 |
| src/glossogen/scenarios/textcraft\_shared\_workspace/tool\_results.py                                  |        7 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/textcraft\_shared\_workspace/world.py                                          |      112 |        6 |       38 |        6 |     92% |161, 181, 183, 199, 205, 226 |
| src/glossogen/scenarios/veyru/\_\_init\_\_.py                                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/case\_event\_conversion.py                                               |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/evaluation/\_\_init\_\_.py                                               |        1 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/evaluation/build\_communication\_rounds.py                               |       18 |        9 |        0 |        0 |     50% | 41, 46-62 |
| src/glossogen/scenarios/veyru/evaluation/metrics/\_\_init\_\_.py                                       |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/events.py                                                                |       12 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/ids.py                                                                   |       44 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/injection\_rendering.py                                                  |      110 |       31 |       62 |       14 |     66% |49, 59-65, 75, 92, 130, 141, 143, 147, 166-181, 186-196, 222, 243, 248, 266 |
| src/glossogen/scenarios/veyru/knobs.py                                                                 |       75 |       12 |       40 |       12 |     79% |102, 109, 120, 126, 161, 163, 183, 189, 191, 196, 198, 204 |
| src/glossogen/scenarios/veyru/outcome\_reconstruction.py                                               |       68 |        8 |       36 |       10 |     83% |44, 51, 108, 111-\>105, 117, 120, 123-\>105, 133, 165, 168 |
| src/glossogen/scenarios/veyru/run\_detail\_extension.py                                                |       46 |        1 |       12 |        0 |     98% |       161 |
| src/glossogen/scenarios/veyru/scenario.py                                                              |      232 |       19 |       68 |       12 |     89% |317, 344, 386, 391, 395, 403, 428, 433, 440, 443, 463, 476-477, 492-505, 525-526 |
| src/glossogen/scenarios/veyru/scripts/\_\_init\_\_.py                                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/scripts/build\_probe\_questions.py                                       |       28 |       28 |        4 |        0 |      0% |    12-105 |
| src/glossogen/scenarios/veyru/scripts/inspect\_replaced\_agent\_input.py                               |       76 |       76 |       30 |        0 |      0% |    22-149 |
| src/glossogen/scenarios/veyru/scripts/repro\_opus47\_refusal.py                                        |      147 |      147 |       50 |        0 |      0% |    22-274 |
| src/glossogen/scenarios/veyru/scripts/run\_baseline\_no\_specialist.py                                 |       79 |       79 |       18 |        0 |      0% |     8-130 |
| src/glossogen/scenarios/veyru/scripts/run\_baseline\_no\_specialist\_opus47.py                         |      118 |      118 |       42 |        0 |      0% |    15-184 |
| src/glossogen/scenarios/veyru/scripts/run\_evals\_no\_specialist.py                                    |       62 |       62 |       16 |        0 |      0% |     9-104 |
| src/glossogen/scenarios/veyru/scripts/run\_smoke\_8.py                                                 |       78 |       78 |       16 |        0 |      0% |     9-128 |
| src/glossogen/scenarios/veyru/stabilization\_judge.py                                                  |       21 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/team\_declaration.py                                                     |       46 |        0 |       14 |        0 |    100% |           |
| src/glossogen/scenarios/veyru/team\_lifecycle.py                                                       |       55 |       28 |       24 |        4 |     44% |71, 78, 86-96, 102, 107-119, 130-158 |
| src/glossogen/scenarios/veyru/tools.py                                                                 |       63 |       20 |       20 |        9 |     65% |42-55, 59, 62-72, 74-84, 88-98, 107-\>118, 138-148, 178, 199-201 |
| src/glossogen/scenarios/veyru/veyru\_cases.py                                                          |       71 |        7 |        8 |        1 |     90% |435, 520-551 |
| src/glossogen/scenarios/veyru/world.py                                                                 |      184 |       29 |       56 |       13 |     82% |135-137, 170, 178, 197, 213-219, 229, 242, 288, 305, 308, 331, 337-342, 388, 390, 424, 443, 447-448, 463 |
| src/glossogen/scenarios/veyru/world\_state.py                                                          |       20 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/\_\_init\_\_.py                                     |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/evaluation/\_\_init\_\_.py                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/events.py                                           |       10 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/fleet\_mode.py                                      |        5 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/ids.py                                              |       24 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/knobs.py                                            |       13 |        2 |        4 |        2 |     76% |    52, 54 |
| src/glossogen/scenarios/warehouse\_robot\_recovery/recovery\_judge.py                                  |       18 |        0 |        0 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/scenario.py                                         |      173 |       18 |       58 |       16 |     84% |194, 210, 224, 234, 248, 259, 271, 275, 285, 289-292, 296, 383, 388, 390, 394, 456 |
| src/glossogen/scenarios/warehouse\_robot\_recovery/team\_declaration.py                                |       13 |        0 |        2 |        0 |    100% |           |
| src/glossogen/scenarios/warehouse\_robot\_recovery/warehouse\_cases.py                                 |       75 |        1 |       18 |        1 |     98% |       351 |
| src/glossogen/scenarios/warehouse\_robot\_recovery/world.py                                            |      109 |       18 |       34 |       13 |     78% |83, 103, 132-140, 150, 160, 177, 217, 219, 224, 230, 237-246, 248, 252-253, 266, 270 |
| src/glossogen/server/\_\_init\_\_.py                                                                   |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/access\_log\_redaction.py                                                         |       38 |        4 |       16 |        4 |     85% |40, 43, 46, 86 |
| src/glossogen/server/app.py                                                                            |       11 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/app\_factory.py                                                                   |      120 |       41 |       18 |        0 |     62% |67-76, 88-91, 100-113, 126-153 |
| src/glossogen/server/error\_logging\_handlers.py                                                       |       15 |        1 |        4 |        1 |     89% |        25 |
| src/glossogen/server/extensions/\_\_init\_\_.py                                                        |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/extensions/server\_extension.py                                                   |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/extensions/server\_extension\_loader.py                                           |       37 |        0 |        8 |        0 |    100% |           |
| src/glossogen/server/extensions/server\_extension\_routes.py                                           |       23 |        0 |       10 |        0 |    100% |           |
| src/glossogen/server/feature\_flags.py                                                                 |       12 |        1 |        2 |        1 |     86% |        24 |
| src/glossogen/server/health\_router.py                                                                 |       12 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/identity/\_\_init\_\_.py                                                          |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/identity/bearer\_credential.py                                                    |       17 |        1 |        8 |        1 |     92% |        18 |
| src/glossogen/server/identity/bootstrap.py                                                             |       12 |        5 |        0 |        0 |     58% |     24-37 |
| src/glossogen/server/identity/identity\_api.py                                                         |        1 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/identity/identity\_entry\_points.py                                               |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/identity/identity\_model.py                                                       |        4 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/identity/identity\_provider.py                                                    |       10 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/identity/identity\_provider\_loader.py                                            |       30 |        0 |        8 |        0 |    100% |           |
| src/glossogen/server/identity/middleware.py                                                            |       99 |        8 |       38 |        3 |     92% |119-120, 124-125, 161, 230-232 |
| src/glossogen/server/identity/provider\_services.py                                                    |       24 |        0 |        8 |        0 |    100% |           |
| src/glossogen/server/mcp/\_\_init\_\_.py                                                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/mcp/asgi\_context.py                                                              |       42 |        2 |       18 |        2 |     93% |44-45, 84-\>83 |
| src/glossogen/server/mcp/browser.py                                                                    |      197 |        4 |       58 |        4 |     97% |117, 185, 198, 215 |
| src/glossogen/server/mcp/consent\_request\_router.py                                                   |       15 |        0 |        4 |        0 |    100% |           |
| src/glossogen/server/mcp/in\_memory\_oauth\_storage.py                                                 |       95 |       17 |       26 |        1 |     80% |128-129, 177-205 |
| src/glossogen/server/mcp/mcp\_tool\_rejection.py                                                       |       14 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/mcp/models.py                                                                     |       33 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/mcp/oauth\_mounting.py                                                            |       50 |        6 |        6 |        1 |     88% |33, 36, 48, 60, 94, 97 |
| src/glossogen/server/mcp/oauth\_provider.py                                                            |      125 |        4 |       26 |        1 |     97% |185, 467-469 |
| src/glossogen/server/mcp/oauth\_records.py                                                             |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/mcp/oauth\_storage.py                                                             |      126 |       84 |       24 |        0 |     28% |44, 48, 56-57, 79-87, 95-96, 122-149, 153-154, 162-163, 180-202, 206-207, 211-212, 220-221, 243-265, 269-270, 274-275, 283-284, 306-322, 335-336, 350-364, 378-380 |
| src/glossogen/server/mcp/oauth\_storage\_port.py                                                       |        6 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/mcp/run\_context.py                                                               |       16 |        0 |        2 |        0 |    100% |           |
| src/glossogen/server/mcp/whoami\_router.py                                                             |       28 |       17 |       10 |        0 |     29% |     40-62 |
| src/glossogen/server/pdf/\_\_init\_\_.py                                                               |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/pdf/export\_data.py                                                               |       78 |        0 |       32 |        1 |     99% | 259-\>261 |
| src/glossogen/server/pdf/html\_renderer.py                                                             |       38 |        2 |        6 |        2 |     91% |    48, 50 |
| src/glossogen/server/pdf/router.py                                                                     |       33 |        1 |        6 |        1 |     95% |        35 |
| src/glossogen/server/response\_models.py                                                               |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/run\_launcher.py                                                                  |       36 |       14 |        2 |        0 |     58% |    62-116 |
| src/glossogen/server/runs/\_\_init\_\_.py                                                              |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/runs/analysis\_record\_cache.py                                                   |       40 |        0 |       10 |        1 |     98% | 100-\>102 |
| src/glossogen/server/runs/analysis\_router.py                                                          |       42 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/runs/archive\_streaming\_response.py                                              |       27 |        3 |        2 |        0 |     90% |     76-78 |
| src/glossogen/server/runs/branch\_sources.py                                                           |       56 |        0 |       10 |        0 |    100% |           |
| src/glossogen/server/runs/bundle\_router.py                                                            |      206 |       25 |       48 |       12 |     85% |83-85, 243, 284, 297, 300, 303, 324, 328, 386-388, 399-400, 411, 448-450, 504, 510-512, 540-541 |
| src/glossogen/server/runs/bundle\_tar\_limits.py                                                       |       38 |        0 |       12 |        1 |     98% |   82-\>88 |
| src/glossogen/server/runs/dashboard\_router.py                                                         |       53 |        1 |        6 |        1 |     97% |        96 |
| src/glossogen/server/runs/dashboard\_store\_resolution.py                                              |       16 |        1 |        4 |        1 |     90% |        26 |
| src/glossogen/server/runs/derived\_run\_references.py                                                  |       99 |        6 |       32 |        3 |     93% |77-84, 238-243, 255 |
| src/glossogen/server/runs/detail\_reader.py                                                            |      253 |       32 |      106 |       11 |     85% |270-275, 295-314, 317, 344-346, 365-383, 394, 402, 480-\>260, 500, 531, 633-634 |
| src/glossogen/server/runs/export\_file\_router.py                                                      |       11 |        0 |        2 |        0 |    100% |           |
| src/glossogen/server/runs/export\_jobs.py                                                              |      133 |        6 |       28 |        0 |     95% |251-253, 257-259 |
| src/glossogen/server/runs/export\_selection.py                                                         |       13 |        0 |        2 |        0 |    100% |           |
| src/glossogen/server/runs/label\_description\_router.py                                                |       30 |        0 |        2 |        0 |    100% |           |
| src/glossogen/server/runs/label\_description\_store\_resolution.py                                     |       11 |        1 |        2 |        1 |     85% |        26 |
| src/glossogen/server/runs/label\_mirror.py                                                             |       76 |        2 |       24 |        2 |     96% |  173, 177 |
| src/glossogen/server/runs/listing.py                                                                   |      217 |        7 |       58 |        4 |     96% |105-107, 183-\>192, 421, 782-783, 788 |
| src/glossogen/server/runs/lookup.py                                                                    |       47 |        0 |       14 |        0 |    100% |           |
| src/glossogen/server/runs/models.py                                                                    |       75 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/runs/multi\_export\_router.py                                                     |      132 |        1 |       28 |        2 |     98% |175, 351-\>353 |
| src/glossogen/server/runs/reasoning\_entries.py                                                        |       19 |        0 |        8 |        0 |    100% |           |
| src/glossogen/server/runs/router.py                                                                    |      259 |       17 |       40 |        3 |     93% |152, 560-578, 618-625, 658-659, 741-742 |
| src/glossogen/server/runs/scenario\_extension.py                                                       |       14 |        0 |        6 |        0 |    100% |           |
| src/glossogen/server/runs/scenario\_openapi.py                                                         |       66 |        0 |       12 |        0 |    100% |           |
| src/glossogen/server/scenarios/\_\_init\_\_.py                                                         |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/scenarios/filterable\_knobs.py                                                    |       72 |        2 |       30 |        3 |     95% |61, 141-\>144, 147 |
| src/glossogen/server/scenarios/models.py                                                               |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/server/scenarios/router.py                                                               |       39 |       12 |        6 |        0 |     69% |     80-98 |
| src/glossogen/server/server\_runtime\_config.py                                                        |       17 |        0 |        4 |        0 |    100% |           |
| src/glossogen/server/versioned\_entry\_points.py                                                       |       43 |        0 |       16 |        0 |    100% |           |
| src/glossogen/telemetry/\_\_init\_\_.py                                                                |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/telemetry/telemetry\_bootstrap.py                                                        |       48 |       33 |        6 |        0 |     28% |47-87, 97-101, 109-112 |
| src/glossogen/telemetry/telemetry\_round\_processor.py                                                 |       29 |       13 |        6 |        0 |     46% |34, 38-40, 50, 54-60, 70 |
| src/glossogen/telemetry/telemetry\_settings.py                                                         |       14 |        0 |        2 |        0 |    100% |           |
| src/glossogen/template\_renderer.py                                                                    |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/testing/\_\_init\_\_.py                                                                  |        8 |        0 |        0 |        0 |    100% |           |
| src/glossogen/testing/metric\_harness.py                                                               |       62 |        1 |        6 |        1 |     97% |       107 |
| src/glossogen/testing/scenario\_registration.py                                                        |       26 |        0 |       10 |        0 |    100% |           |
| src/glossogen/testing/scenario\_runtime.py                                                             |      102 |       14 |       42 |       14 |     81% |156, 162, 205, 207, 212, 218, 235, 243, 248, 257, 260, 268, 270, 280 |
| src/glossogen/testing/scripted\_agent.py                                                               |      118 |        4 |       36 |        4 |     95% |180, 231, 235, 254 |
| src/glossogen/testing/simulation\_harness.py                                                           |      174 |        5 |       22 |        3 |     96% |189, 205, 432, 455-456 |
| src/glossogen/testing/smoke\_scenario.py                                                               |       90 |        1 |        4 |        1 |     98% |       207 |
| src/glossogen/testing/stub\_llm\_provider.py                                                           |       25 |        1 |        4 |        1 |     93% |        67 |
| src/glossogen/thread\_export/\_\_init\_\_.py                                                           |        0 |        0 |        0 |        0 |    100% |           |
| src/glossogen/thread\_export/export\_agent\_thread.py                                                  |       56 |        1 |       18 |        1 |     97% |        72 |
| src/glossogen/thread\_export/provider\_thread\_serializer.py                                           |       96 |        0 |       64 |        4 |     98% |114-\>107, 135-\>129, 171-\>165, 207-\>202 |
| src/glossogen/thread\_export/thread\_export\_models.py                                                 |       38 |        0 |        4 |        0 |    100% |           |
| **TOTAL**                                                                                              | **34135** | **3936** | **9690** | **1226** | **86%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/agencyenterprise/GlossoGen/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/agencyenterprise/GlossoGen/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/agencyenterprise/GlossoGen/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/agencyenterprise/GlossoGen/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fagencyenterprise%2FGlossoGen%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/agencyenterprise/GlossoGen/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.