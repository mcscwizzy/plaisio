FROM python:3.12-slim

ARG BHF_HEBREW_LEXICON_REVISION=21c9add13bc727d3a951361778e97e3ff7afd1ce
ARG BHF_STRONGS_REVISION=0acd2f251c2d35ff8db2dece4e0593979d3ac223
ARG BHF_OSHB_REVISION=3d15126fb1ef74867fc1434be1942e837932691f
ARG BHF_MORPHGNT_REVISION=aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d
ARG BHF_MACULA_GREEK_REVISION=8423afe47b9e8f24b7772e808af45c7159a6fe7e
ARG BHF_STEPBIBLE_REVISION=5de0a47f35f0fc13dfe1430d104e5db8a4285f9c
ARG BHF_TYNDALE_ARCHIVE_URL=https://tyndaleopenresources.com/wp-content/themes/tyndale-openresources/files/tyndale_open-studynotes.zip
ARG BHF_TYNDALE_ARCHIVE_SHA256=7b4d5ae088449d5a6925170c4b89b978acee2f78f73dc6b8a278fa948a7e8498

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV BHF_MEMORY_PATH=/app/.bhf-data/sessions
ENV BHF_CKL_BACKEND=sqlite
ENV BHF_CKL_DATABASE_PATH=/app/.bhf/ckl.sqlite
ENV BHF_CKL_STALE_DATABASE_POLICY=error
ENV BHF_DATA_DIR=/app/.bhf-data
ENV BHF_COMMENTARY_SEED_POLICY=missing
# The Docker build generates seeded lexical and commentary databases. At
# runtime the entrypoint copies them into the mounted .bhf volume according to
# their respective seed policies and applies study-data migrations, including
# reviewed archaeology records and media.
ENV BHF_LEXICAL_DATABASE_PATH=/app/.bhf-data/lexicon.sqlite

WORKDIR /app

RUN groupadd --gid 1000 bhf \
    && useradd --uid 1000 --gid bhf --home-dir /app --shell /usr/sbin/nologin bhf

COPY . .
RUN pip install --no-cache-dir .

RUN chmod +x /app/scripts/docker-entrypoint.sh \
    && chmod +x /app/scripts/build-tyndale-database.sh \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git \
    && mkdir -p /tmp/bhf-lexical-sources /tmp/bhf-lexical-sources/stepbible /tmp/bhf-commentary /app/.bhf-seed \
    && /app/scripts/build-tyndale-database.sh \
        /tmp/bhf-commentary/tyndale_open-studynotes.zip \
        /app/.bhf-seed/commentary.sqlite \
        "$BHF_TYNDALE_ARCHIVE_URL" \
        "$BHF_TYNDALE_ARCHIVE_SHA256" \
    && git clone https://github.com/openscriptures/HebrewLexicon /tmp/bhf-lexical-sources/HebrewLexicon \
    && git -C /tmp/bhf-lexical-sources/HebrewLexicon checkout "$BHF_HEBREW_LEXICON_REVISION" \
    && curl -fsSL --retry 3 -o "/tmp/bhf-lexical-sources/stepbible/TBESG - Translators Brief lexicon of Extended Strongs for Greek - STEPBible.org CC BY.txt" \
        "https://raw.githubusercontent.com/STEPBible/STEPBible-Data/${BHF_STEPBIBLE_REVISION}/Lexicons/TBESG%20-%20Translators%20Brief%20lexicon%20of%20Extended%20Strongs%20for%20Greek%20-%20STEPBible.org%20CC%20BY.txt" \
    && curl -fsSL --retry 3 -o "/tmp/bhf-lexical-sources/stepbible/TEHMC - Translators Expansion of Hebrew Morphology Codes - STEPBible.org CC BY.txt" \
        "https://raw.githubusercontent.com/STEPBible/STEPBible-Data/${BHF_STEPBIBLE_REVISION}/Morphology%20codes/TEHMC%20-%20Translators%20Expansion%20of%20Hebrew%20Morphology%20Codes%20-%20STEPBible.org%20CC%20BY.txt" \
    && curl -fsSL --retry 3 -o "/tmp/bhf-lexical-sources/stepbible/TEGMC - Translators Expansion of Greek Morphhology Codes - STEPBible.org CC BY.txt" \
        "https://raw.githubusercontent.com/STEPBible/STEPBible-Data/${BHF_STEPBIBLE_REVISION}/Morphology%20codes/TEGMC%20-%20Translators%20Expansion%20of%20Greek%20Morphhology%20Codes%20-%20STEPBible.org%20CC%20BY.txt" \
    && git clone https://github.com/openscriptures/strongs /tmp/bhf-lexical-sources/strongs \
    && git -C /tmp/bhf-lexical-sources/strongs checkout "$BHF_STRONGS_REVISION" \
    && git clone https://github.com/openscriptures/morphhb /tmp/bhf-lexical-sources/morphhb \
    && git -C /tmp/bhf-lexical-sources/morphhb checkout "$BHF_OSHB_REVISION" \
    && git clone https://github.com/morphgnt/sblgnt /tmp/bhf-lexical-sources/morphgnt-sblgnt \
    && git -C /tmp/bhf-lexical-sources/morphgnt-sblgnt checkout "$BHF_MORPHGNT_REVISION" \
    && git clone https://github.com/Clear-Bible/macula-greek /tmp/bhf-lexical-sources/macula-greek \
    && git -C /tmp/bhf-lexical-sources/macula-greek checkout "$BHF_MACULA_GREEK_REVISION" \
    && python -m framework.lexical.tools.build_lexicon_database \
        --hebrew /tmp/bhf-lexical-sources/HebrewLexicon/HebrewStrong.xml \
        --greek /tmp/bhf-lexical-sources/strongs/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml \
        --output /app/.bhf-seed/lexicon.sqlite \
        --hebrew-revision "$BHF_HEBREW_LEXICON_REVISION" \
        --greek-revision "$BHF_STRONGS_REVISION" \
        --hebrew-license "CC BY 4.0" \
        --hebrew-license-url https://creativecommons.org/licenses/by/4.0/ \
        --hebrew-redistribution-status "Redistribution allowed with attribution; underlying BDB/Strong's text public domain" \
        --greek-license "Public Domain -- Copy Freely (strongsgreek.xml XML prologue); XML e-text prepared by Ulrik Petersen" \
        --greek-license-url "https://github.com/openscriptures/strongs/blob/0acd2f251c2d35ff8db2dece4e0593979d3ac223/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml" \
        --greek-attribution "Strong's Exhaustive Concordance (1890) by James Strong; XML e-text prepared by Ulrik Petersen (Open Scriptures strongs)" \
        --greek-redistribution-status "Public domain XML text per prologue; upstream repository build script GPL 3.0 is not imported" \
    && python -m framework.lexical.tools.import_verse_tokens \
        --database /app/.bhf-seed/lexicon.sqlite \
        --oshb-osis-dir /tmp/bhf-lexical-sources/morphhb/wlc \
        --source-name OSHB \
        --source-url https://github.com/openscriptures/morphhb \
        --revision "$BHF_OSHB_REVISION" \
        --license "CC BY 4.0" \
        --license-url https://creativecommons.org/licenses/by/4.0/ \
        --redistribution-status "CC BY 4.0 attribution required; combined dataset under CC BY-SA 4.0 with composite attribution and changes notice (see framework/lexical/database/DATA-LICENSE.md)" \
        --attribution "Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb" \
        --rebuild-tokens \
    && python -m framework.lexical.tools.import_verse_tokens \
        --database /app/.bhf-seed/lexicon.sqlite \
        --morphgnt-dir /tmp/bhf-lexical-sources/morphgnt-sblgnt \
        --source-name "MorphGNT SBLGNT" \
        --source-url https://github.com/morphgnt/sblgnt \
        --revision "$BHF_MORPHGNT_REVISION" \
        --license "Morphology/lemmatization CC BY-SA 3.0; SBLGNT text CC BY 4.0 (official license endpoint); pinned README references SBLGNT EULA endpoint" \
        --license-url "https://creativecommons.org/licenses/by-sa/3.0/; https://creativecommons.org/licenses/by/4.0/; http://sblgnt.com/license/" \
        --redistribution-status "Morphology CC BY-SA 3.0 share-alike; SBLGNT text CC BY 4.0 attribution; combined DB/archive distributed under CC BY-SA 4.0 with composite attribution and changes notice (see framework/lexical/database/DATA-LICENSE.md)" \
        --attribution "Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition, Version 6.12, DOI 10.5281/zenodo.376200; SBLGNT copyright 2010 Society of Biblical Literature and Logos Bible Software" \
    && python -m framework.lexical.tools.import_greek_strongs \
        --database /app/.bhf-seed/lexicon.sqlite \
        --macula-dir /tmp/bhf-lexical-sources/macula-greek/SBLGNT/lowfat \
        --greek-dictionary /tmp/bhf-lexical-sources/strongs/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml \
        --revision "$BHF_MACULA_GREEK_REVISION" \
        --license "CC BY 4.0" \
        --license-url https://creativecommons.org/licenses/by/4.0/ \
        --attribution "MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/" \
        --redistribution-status "CC BY 4.0 attribution required; uses MACULA strong/lemma mapping fields and surface-form compatibility evidence only (no MACULA glosses, senses, semantic domains, or SBLGNT text; SBLGNT surface text is imported separately from MorphGNT)" \
    && python -m framework.lexical.tools.import_verse_map \
        --database /app/.bhf-seed/lexicon.sqlite \
        --verse-map /tmp/bhf-lexical-sources/morphhb/wlc/VerseMap.xml \
        --revision "$BHF_OSHB_REVISION" \
        --license "CC BY 4.0" \
        --license-url https://creativecommons.org/licenses/by/4.0/ \
        --attribution "Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb" \
        --redistribution-status "CC BY 4.0 attribution required; combined dataset under CC BY-SA 4.0 with composite attribution and changes notice (see framework/lexical/database/DATA-LICENSE.md)" \
    && python -m framework.lexical.tools.build_word_forms \
        --database /app/.bhf-seed/lexicon.sqlite \
    && python -m framework.lexical.tools.import_lexical_depth \
        --database /app/.bhf-seed/lexicon.sqlite \
        --bdb /tmp/bhf-lexical-sources/HebrewLexicon/BrownDriverBriggs.xml \
        --lexical-index /tmp/bhf-lexical-sources/HebrewLexicon/LexicalIndex.xml \
        --tbesg "/tmp/bhf-lexical-sources/stepbible/TBESG - Translators Brief lexicon of Extended Strongs for Greek - STEPBible.org CC BY.txt" \
        --tehmc "/tmp/bhf-lexical-sources/stepbible/TEHMC - Translators Expansion of Hebrew Morphology Codes - STEPBible.org CC BY.txt" \
        --tegmc "/tmp/bhf-lexical-sources/stepbible/TEGMC - Translators Expansion of Greek Morphhology Codes - STEPBible.org CC BY.txt" \
        --bdb-revision "$BHF_HEBREW_LEXICON_REVISION" \
        --stepbible-revision "$BHF_STEPBIBLE_REVISION" \
    && python -m framework.lexical.tools.logical_hash \
        --database /app/.bhf-seed/lexicon.sqlite \
        --stamp \
    && python -m framework.lexical.tools.validate_lexicon --strict /app/.bhf-seed/lexicon.sqlite \
    && python -m framework.lexical.tools.smoke_lexicon --database /app/.bhf-seed/lexicon.sqlite \
    && rm -rf /tmp/bhf-lexical-sources /tmp/bhf-commentary \
    && apt-get purge -y --auto-remove git \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /app/.bhf /app/.bhf-data/sessions \
    && python -m framework.canonical_library prepare-db --output /app/.bhf/ckl.sqlite \
    && python -m framework.canonical_library verify-db --database /app/.bhf/ckl.sqlite --skip-fingerprint \
    && chown -R bhf:bhf /app

USER bhf

EXPOSE 8080

ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
CMD ["uvicorn", "bhf_web.app:app", "--host", "0.0.0.0", "--port", "8080"]
