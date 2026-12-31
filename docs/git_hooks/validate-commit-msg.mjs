#!/usr/bin/env node

/**
 * Git Hook Script: validate-commit-msg.mjs
 *
 * Validates commit messages against Conventional Commits specification.
 * Called by the commit-msg hook.
 *
 * @see https://www.conventionalcommits.org/
 */

import { readFileSync } from "node:fs";

// Hook arguments provided by Git
const commitMsgFile = process.argv[2];

// Valid commit types for Conventional Commits
const VALID_TYPES = [
	"feat", // New feature (minor version bump)
	"fix", // Bug fix (patch version bump)
	"docs", // Documentation only
	"style", // Code style (formatting, semicolons, etc.)
	"refactor", // Code refactoring
	"perf", // Performance improvement
	"test", // Adding/updating tests
	"build", // Build system changes
	"ci", // CI configuration changes
	"chore", // Maintenance tasks
	"revert", // Reverting previous commits
];

// Conventional Commits regex pattern
// Format: type(scope)?: description
// With optional breaking change marker (!)
const CONVENTIONAL_COMMIT_PATTERN = new RegExp(
	`^(${VALID_TYPES.join("|")})(\\(.+\\))?!?:\\s.+`,
);

// Special patterns to allow (bypass validation)
const SPECIAL_PATTERNS = [
	/^Merge /, // Merge commits
	/^Revert "/, // Revert commits
	/^Initial commit$/, // Initial commit
	/^fixup! /, // Fixup commits for interactive rebase
	/^squash! /, // Squash commits for interactive rebase
	/^WIP:/i, // Work in progress (case insensitive)
];

// Suffixes to strip before validation
const SUFFIXES_TO_STRIP = [
	/\s*\[skip-ci\]\s*$/i,
	/\s*\[ci skip\]\s*$/i,
	/\s*\[no-ci\]\s*$/i,
];

/**
 * Read and clean the commit message
 */
function getCommitMessage() {
	try {
		const fullMessage = readFileSync(commitMsgFile, "utf8");

		// Get only the first non-comment, non-empty line
		const lines = fullMessage.split("\n");
		for (const line of lines) {
			const trimmed = line.trim();
			// Skip empty lines and comments
			if (trimmed && !trimmed.startsWith("#")) {
				return trimmed;
			}
		}
		return "";
	} catch (error) {
		console.error(`Error reading commit message file: ${error.message}`);
		process.exit(1);
	}
}

/**
 * Strip known suffixes from the message for validation
 */
function stripSuffixes(message) {
	let cleaned = message;
	for (const pattern of SUFFIXES_TO_STRIP) {
		cleaned = cleaned.replace(pattern, "");
	}
	return cleaned.trim();
}

/**
 * Check if message matches any special pattern
 */
function isSpecialCommit(message) {
	return SPECIAL_PATTERNS.some((pattern) => pattern.test(message));
}

/**
 * Print helpful error message
 */
function printError(message) {
	console.error(`
ERROR: Commit message does not follow Conventional Commits format.

Your message: "${message}"

Expected format: <type>(<scope>): <description>

Valid types:
  feat:     New feature (triggers minor version bump)
  fix:      Bug fix (triggers patch version bump)
  docs:     Documentation only
  style:    Code style/formatting
  refactor: Code restructuring
  perf:     Performance improvement
  test:     Adding/updating tests
  build:    Build system/dependencies
  ci:       CI configuration
  chore:    Maintenance

Examples:
  feat: add grayscale output
  fix(cli): keep page order after conversion
  docs: update README installation steps
  feat!: rename the output folder (breaking change)
  refactor(orientation): simplify the vote

Breaking changes:
  Add ! after type: feat!: new output layout
  Or include "BREAKING CHANGE:" in body

Note: Suffixes like [skip-ci] are allowed.
`);
}

/**
 * Main validation function
 */
function main() {
	const rawMessage = getCommitMessage();

	// Empty message check
	if (!rawMessage) {
		console.error("ERROR: Commit message is empty.");
		process.exit(1);
	}

	// Check for special commits (merge, revert, etc.)
	if (isSpecialCommit(rawMessage)) {
		process.exit(0);
	}

	// Strip suffixes for validation
	const messageToValidate = stripSuffixes(rawMessage);

	// Validate against Conventional Commits pattern
	if (CONVENTIONAL_COMMIT_PATTERN.test(messageToValidate)) {
		process.exit(0);
	}

	// Validation failed
	printError(rawMessage);
	process.exit(1);
}

// Run validation
main();
