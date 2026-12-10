{
  description = "korrigan: a tiny pixel Claude that dances on your Linux desktop when music plays";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: {
        default = self.packages.${pkgs.stdenv.hostPlatform.system}.korrigan;
        korrigan = pkgs.callPackage ./package.nix { };
      });

      apps = forAll (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.korrigan}/bin/korrigan";
          meta.description = "A tiny pixel Claude that dances when music plays";
        };
      });

      overlays.default = final: _prev: { korrigan = final.callPackage ./package.nix { }; };

      devShells = forAll (pkgs: { default = import ./shell.nix { inherit pkgs; }; });
    };
}
