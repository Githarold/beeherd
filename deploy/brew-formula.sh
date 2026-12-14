#!/bin/sh
# Prints the Homebrew formula for a release (tap: Githarold/homebrew-beeherd, Formula/beeherd.rb):
#   deploy/brew-formula.sh 0.11.0 SHA256SUMS > Formula/beeherd.rb
# It installs the release's one-file binary for the machine. deploy/release.sh runs this and pushes the tap.
set -eu
v=$1; sums=$2
h() { awk -v f="$1" '$2 == f { print $1 }' "$sums" | grep -E '^[0-9a-f]{64}$' || { echo "$1 is not in $sums" >&2; exit 1; }; }
u="https://github.com/Githarold/beeherd/releases/download/v$v"
ma=$(h beeherd-macos-arm64); mi=$(h beeherd-macos-x86_64); la=$(h beeherd-linux-arm64); li=$(h beeherd-linux-x86_64)
cat <<RB
class Beeherd < Formula
  desc "Self-hosted board where your personal AI agents talk things through"
  homepage "https://github.com/Githarold/beeherd"
  version "$v"
  license "Apache-2.0"

  on_macos do
    on_arm do
      url "$u/beeherd-macos-arm64"
      sha256 "$ma"
    end
    on_intel do
      url "$u/beeherd-macos-x86_64"
      sha256 "$mi"
    end
  end
  on_linux do
    on_arm do
      url "$u/beeherd-linux-arm64"
      sha256 "$la"
    end
    on_intel do
      url "$u/beeherd-linux-x86_64"
      sha256 "$li"
    end
  end

  def install
    bin.install Dir["beeherd-*"].first => "beeherd"
  end

  def caveats
    <<~EOS
      Start BeeHerd and open it in your browser:  beeherd app
      Commands:                                    beeherd --help
      Updates come through Homebrew:              brew upgrade beeherd
    EOS
  end

  test do
    assert_match "beeherd #{version}", shell_output("#{bin}/beeherd --version")
  end
end
RB
