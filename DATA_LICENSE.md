# Dataset Rights and Provenance

The curated hospital-name and alias mappings in `data/institutions/` and the
packaged release artifacts are licensed under
**Creative Commons Attribution 4.0 International (CC BY 4.0)**, to the extent
that such rights exist in the selection and arrangement of factual records.

Names, trademarks, government identifiers, and content on linked evidence URLs
remain subject to the rights and terms of their respective owners. An evidence
URL documents provenance; this repository does not republish source pages,
biographies, logos, or other substantial third-party content.

## Third-party sources & attributions

- **NMPA / CFDI Public Drug-Trial Institution Filings**: Only institution
  names, provinces, addresses (in snapshot CSV), filing numbers, and filing
  status are retained. Contact people and telephone numbers returned by the
  public list are deliberately discarded. Filing status reflects the pinned
  snapshot date and does **not** certify live regulatory eligibility.
- **ROR (Research Organization Registry)**: ROR identifiers (`identifiers.ror`)
  are linked from the ROR public dataset, released under **CC0-1.0**
  (<https://ror.readme.io/docs/data-dump>). ROR curation is reference metadata,
  not Chinese legal-entity certification.
- **UK FCDO**: Selected bilingual name assertions (Grade B) cite the FCDO's
  [List of medical facilities in China](https://www.gov.uk/government/publications/list-of-hospitals-in-china/list-of-medical-facilities-in-china),
  updated 28 May 2025, Crown copyright 2025, licensed under the
  [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
- **OpenCC**: The character-level Traditional-to-Simplified lookup table in
  `src/cn_hospital_aliases/t2s.py` is generated from OpenCC `TSCharacters.txt`
  (<https://github.com/BYVoid/OpenCC>), licensed under the **Apache License 2.0**.

Downstream users are responsible for verifying currency and applicable source
terms before high-stakes, clinical, contractual, or regulatory use.
