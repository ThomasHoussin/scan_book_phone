#!/usr/bin/env node

/**
 * Git Hook Script: generate-commit-msg.mjs
 *
 * Automatically generates commit messages using the selected AI CLI by analyzing
 * staged changes. This script is called by the prepare-commit-msg hook.
 */

import { execSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const AI_PROVIDER = "claude"; // "codex" or "claude"
const CODEX_MODEL = "gpt-6-luna";
const CODEX_REASONING_EFFORT = "high";
const CLAUDE_MODEL = "haiku";
const AI_TIMEOUT_MS = 120000;

// Hook arguments provided by Git
const commitMsgFile = process.argv[2]; // Path to COMMIT_EDITMSG
const commitSource = process.argv[3]; // commit source: message, template, merge, squash, commit
const _commitSHA = process.argv[4]; // SHA-1 for amend/rebase

/**
 * Check if we should generate a commit message
 * Skip for: merge commits, squash, cherry-pick, rebase, amend with existing message
 */
function shouldGenerateMessage() {
	// Don't generate for merge/squash commits (they have their own templates)
	if (commitSource === "merge" || commitSource === "squash") {
		return false;
	}

	// Don't generate if commit message already provided via -m flag
	if (commitSource === "message") {
		return false;
	}

	// Don't generate for cherry-pick or other special commits
	if (commitSource === "commit") {
		return false;
	}

	// Check if there's already content in the commit message file
	const existingMessage = readFileSync(commitMsgFile, "utf8").trim();
	const hasContent =
		existingMessage.length > 0 && !existingMessage.startsWith("#");

	if (hasContent) {
		return false;
	}

	return true;
}

/**
 * Get the diff of staged changes
 */
function getStagedDiff() {
	try {
		// Get summary of changes
		const diffStat = execSync("git diff --cached --stat", {
			encoding: "utf8",
			maxBuffer: 10 * 1024 * 1024,
		});

		// Preserve file status and metadata-only changes such as executable bits.
		const diffNameStatus = execSync("git diff --cached --name-status", {
			encoding: "utf8",
			maxBuffer: 10 * 1024 * 1024,
		});
		const diffSummary = execSync("git diff --cached --summary", {
			encoding: "utf8",
			maxBuffer: 10 * 1024 * 1024,
		});

		// Keep enough semantic detail for mixed commits while limiting prompt size.
		const diffDetails = execSync(
			"git diff --cached --diff-algorithm=minimal --unified=2 --inter-hunk-context=20",
			{
				encoding: "utf8",
				maxBuffer: 10 * 1024 * 1024,
			},
		);

		return { diffStat, diffNameStatus, diffSummary, diffDetails };
	} catch (error) {
		console.error("Error getting git diff:", error.message);
		return null;
	}
}

/**
 * Build the prompt sent to the selected AI CLI.
 */
function buildPrompt(diffStat, diffNameStatus, diffSummary, diffDetails) {
	const maxDiffLength = 30000;
	const truncatedDiff =
		diffDetails.length > maxDiffLength
			? `${diffDetails.substring(0, maxDiffLength)}\n\n... (diff truncated for brevity)`
			: diffDetails;

	return `Generate only a Conventional Commit message for the staged changes below.

FORMAT:
<type>(<scope>): <subject>

- <material secondary concern>

TYPES: feat|fix|docs|style|refactor|perf|test|build|ci|chore

REQUIREMENTS:
- Output only the commit message, without analysis, labels, or code fences
- First line: maximum 72 characters, imperative mood, no final period
- Scope is optional; prefer: cli, orientation, aglaia, docs, agents
- Use ! for breaking changes: feat!: or fix(api)!:
- Use only the supplied staged-change data; do not inspect the repository
- First inventory every materially independent concern, then choose the subject
- The subject must describe the dominant purpose of the staged changes
- If there are two or more independent concerns, a body is REQUIRED
- In that body, use 1 to 5 concise "- " bullets covering every independent concern
- Group implementation, tests, dependencies, and documentation for the same concern
- Never omit auth, security, credentials, API behavior, runtime, build, deployment,
  configuration, or developer-workflow changes merely because they touch few lines
- Preserve exact names for distinct providers, runtimes, services, and capabilities
- When comments are removed around a block, inspect and describe the revealed block
- Mention metadata-only changes when they affect behavior, such as executable hooks
- Omit the body only when every staged change supports one coherent concern

FILE STATUS:
${diffNameStatus}

METADATA CHANGES:
${diffSummary || "(none)"}

DIFF STAT:
${diffStat}

COMPACT DIFF:
${truncatedDiff}`;
}

/**
 * Remove common model formatting around the generated message.
 */
function cleanGeneratedMessage(message) {
	let cleanedMessage = message.trim();

	cleanedMessage = cleanedMessage
		.replace(/^```[\w]*\n?/, "")
		.replace(/\n?```$/, "");
	cleanedMessage = cleanedMessage.replace(/^`+/, "").replace(/`+$/, "");

	const preamblePatterns = [
		/^Based on .*?(?:message|analysis|diff)[:\s]*\n*/i,
		/^Here(?:'s| is) the .*?message[:\s]*\n*/i,
		/^The commit message[:\s]*\n*/i,
		/^Commit message[:\s]*\n*/i,
	];

	for (const pattern of preamblePatterns) {
		cleanedMessage = cleanedMessage.replace(pattern, "");
	}

	return cleanedMessage.trim();
}

/**
 * Quote a generated temporary path for the current command shell.
 */
function shellQuote(value) {
	if (process.platform === "win32") {
		return `"${value.replace(/"/g, '""')}"`;
	}
	return `'${value.replace(/'/g, "'\\''")}'`;
}

/**
 * Generate a commit message using Codex CLI.
 */
function generateWithCodex(prompt, tempDir) {
	const outputFile = join(tempDir, "codex-last-message.txt");

	const command =
		`codex exec --color never --ephemeral --ignore-user-config ` +
		`--skip-git-repo-check -C ${shellQuote(tempDir)} -s read-only ` +
		`-m ${CODEX_MODEL} ` +
		`-c model_reasoning_effort=${CODEX_REASONING_EFFORT} ` +
		`-o ${shellQuote(outputFile)} -`;

	execSync(command, {
		input: prompt,
		encoding: "utf8",
		timeout: AI_TIMEOUT_MS,
		maxBuffer: 10 * 1024 * 1024,
		stdio: ["pipe", "pipe", "pipe"],
	});

	return cleanGeneratedMessage(readFileSync(outputFile, "utf8"));
}

/**
 * Generate a commit message using Claude CLI without loading project context.
 * Avoids --bare, which only accepts ANTHROPIC_API_KEY and ignores the
 * subscription login; an empty --setting-sources skips user/project settings
 * and hooks instead.
 */
function generateWithClaude(prompt, tempDir) {
	const command =
		`claude -p --model ${CLAUDE_MODEL} --tools "" ` +
		`--strict-mcp-config --no-chrome --no-session-persistence ` +
		`--setting-sources "" --disable-slash-commands --output-format text`;

	const commitMessage = execSync(command, {
		cwd: tempDir,
		input: prompt,
		encoding: "utf8",
		timeout: AI_TIMEOUT_MS,
		maxBuffer: 10 * 1024 * 1024,
		stdio: ["pipe", "pipe", "pipe"],
	});

	return cleanGeneratedMessage(commitMessage);
}

/**
 * Generate a commit message using the configured AI provider.
 */
function generateCommitMessage(
	diffStat,
	diffNameStatus,
	diffSummary,
	diffDetails,
) {
	if (AI_PROVIDER !== "codex" && AI_PROVIDER !== "claude") {
		console.error(
			`Unsupported AI provider "${AI_PROVIDER}". Use "codex" or "claude".`,
		);
		return null;
	}

	const tempDir = mkdtempSync(join(tmpdir(), "commit-msg-"));
	const prompt = buildPrompt(
		diffStat,
		diffNameStatus,
		diffSummary,
		diffDetails,
	);

	try {
		if (AI_PROVIDER === "claude") {
			return generateWithClaude(prompt, tempDir);
		}

		return generateWithCodex(prompt, tempDir);
	} catch (error) {
		const providerName = AI_PROVIDER === "claude" ? "Claude CLI" : "Codex CLI";
		console.error(`Error calling ${providerName}:`, error.message);
		console.error(
			`Make sure ${providerName} is installed, logged in, and in your PATH`,
		);
		console.error("Continuing with empty commit message...");
		return null;
	} finally {
		rmSync(tempDir, { recursive: true, force: true });
	}
}

/**
 * Main hook execution
 */
function main() {
	// Check if we should generate a message
	if (!shouldGenerateMessage()) {
		// console.log('Skipping commit message generation (merge/existing message/etc.)');
		process.exit(0);
	}

	const providerLabel =
		AI_PROVIDER === "claude"
			? `Claude CLI (${CLAUDE_MODEL})`
			: `Codex CLI (${CODEX_MODEL})`;
	console.log(`Generating commit message with ${providerLabel}...`);

	// Get staged changes
	const diff = getStagedDiff();
	if (!diff) {
		console.error(
			"Could not retrieve staged changes. Continuing without generated message.",
		);
		process.exit(0);
	}

	// Check if there are actually staged changes
	if (!diff.diffStat.trim()) {
		console.log("No staged changes found. Skipping message generation.");
		process.exit(0);
	}

	const generatedMessage = generateCommitMessage(
		diff.diffStat,
		diff.diffNameStatus,
		diff.diffSummary,
		diff.diffDetails,
	);

	if (generatedMessage) {
		writeFileSync(commitMsgFile, `${generatedMessage}\n`, "utf8");
		console.log(`Commit message generated successfully with ${providerLabel}.`);
	} else {
		console.log("Failed to generate message. You can write it manually.");
	}

	process.exit(0);
}

// Run the hook
main();
