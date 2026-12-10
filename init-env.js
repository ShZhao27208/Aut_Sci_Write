#!/usr/bin/env node

import fs from 'fs';
import os from 'os';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const ROOT_DIR = path.dirname(__filename);
const SKILLS_DIR = path.join(ROOT_DIR, 'skills');

export const SKILL_ENV_SPEC = {
  'sci-search': {
    description: 'Literature search and metadata providers.',
    vars: {
      WOS_API_KEY: 'Web of Science Starter API key.',
      SCOPUS_API_KEY: 'Elsevier Scopus API key.',
      SPRINGER_API_KEY: 'Springer Nature Metadata API key.',
      SPRINGER_OA_API_KEY: 'Springer Nature Open Access API key.',
      SEMANTIC_SCHOLAR_API_KEY: 'Semantic Scholar API key.',
      OPENALEX_EMAIL: 'Contact email for the OpenAlex polite pool.',
      NCBI_API_KEY: 'NCBI E-utilities API key.',
      NCBI_EMAIL: 'Contact email for NCBI E-utilities.',
      NCBI_TOOL: 'NCBI tool name.',
    },
  },
  'sci-download': {
    description: 'Publisher and open-access PDF download providers.',
    vars: {
      ELSEVIER_API_KEY: 'Elsevier Article Retrieval API key.',
      ELSEVIER_INSTTOKEN: 'Elsevier institutional token.',
      IEEE_API_KEY: 'IEEE Xplore API key.',
      UNPAYWALL_EMAIL: 'Contact email required by Unpaywall.',
    },
  },
  'sci-zotero': {
    description: 'Zotero library integration.',
    vars: {
      ZOTERO_API_KEY: 'Zotero API key.',
      ZOTERO_USER_ID: 'Zotero personal library user ID.',
      ZOTERO_GROUP_ID: 'Zotero group library ID.',
    },
  },
};

function parseEnv(content) {
  const values = {};
  for (const rawLine of content.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#') || !line.includes('=')) continue;
    const idx = line.indexOf('=');
    const key = line.slice(0, idx).trim();
    const value = line.slice(idx + 1).trim().replace(/^['"]|['"]$/g, '');
    if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) values[key] = value;
  }
  return values;
}

function allVariables() {
  const variables = new Map();
  for (const spec of Object.values(SKILL_ENV_SPEC)) {
    for (const [key, help] of Object.entries(spec.vars)) variables.set(key, help);
  }
  return variables;
}

function serializeEnv(values) {
  const lines = [
    '# Aut_Sci_Write unified environment file.',
    '# This file may contain API keys. Do not commit, publish, or redistribute it.',
    '',
  ];
  for (const [key, help] of allVariables()) {
    lines.push(`# ${help}`);
    lines.push(`${key}=${values[key] || ''}`);
    lines.push('');
  }
  return lines.join('\n');
}

function readLegacyValues() {
  const values = {};
  const conflicts = [];
  if (!fs.existsSync(SKILLS_DIR)) return { values, conflicts };
  for (const skillName of Object.keys(SKILL_ENV_SPEC)) {
    const legacyPath = path.join(SKILLS_DIR, skillName, '.env');
    if (!fs.existsSync(legacyPath) || !fs.statSync(legacyPath).isFile()) continue;
    for (const [key, value] of Object.entries(parseEnv(fs.readFileSync(legacyPath, 'utf8')))) {
      if (!value) continue;
      if (values[key] && values[key] !== value) {
        conflicts.push(`${key}: keeping the first legacy value found`);
      } else {
        values[key] = value;
      }
    }
  }
  return { values, conflicts };
}

export function initializeSkillEnvs() {
  const envDir = process.env.AUT_SCI_WRITE_ENV_DIR || path.join(os.homedir(), '.aut_sci_write');
  const envPath = path.join(envDir, '.env');
  fs.mkdirSync(envDir, { recursive: true, mode: 0o700 });

  const isFile = fs.existsSync(envPath) && fs.statSync(envPath).isFile();
  const current = isFile ? parseEnv(fs.readFileSync(envPath, 'utf8')) : {};
  const legacy = readLegacyValues();
  const values = { ...legacy.values, ...current };
  const next = serializeEnv(values);
  const previous = isFile ? fs.readFileSync(envPath, 'utf8') : '';
  const created = previous ? [] : [envPath];
  const updated = previous && previous !== next ? [envPath] : [];
  if (previous !== next) fs.writeFileSync(envPath, next, { encoding: 'utf8', mode: 0o600 });
  try { fs.chmodSync(envPath, 0o600); } catch {}

  const migrated = Object.keys(legacy.values).filter((key) => !current[key]);
  return {
    created,
    updated,
    synced: migrated,
    conflicts: legacy.conflicts,
    skipped: false,
    envPath,
    message: created.length || updated.length
      ? '[Aut_Sci_Write] Unified environment initialization complete.'
      : '[Aut_Sci_Write] Unified environment file is already initialized.',
  };
}

function printResult(result) {
  console.log(result.message);
  console.log(`  Config: ${result.envPath}`);
  if (result.synced.length) console.log(`  Migrated legacy values: ${result.synced.join(', ')}`);
  if (result.conflicts.length) console.log(`  Warning: ${result.conflicts.join('; ')}`);
  console.log('  Notice: this file may contain API keys. Do not commit or redistribute it.');
}

if (path.resolve(process.argv[1] || '') === __filename) printResult(initializeSkillEnvs());
