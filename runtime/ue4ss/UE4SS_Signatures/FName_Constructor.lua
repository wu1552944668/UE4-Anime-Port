-- Exact unique AOB for FName::FName(const WIDECHAR*, EFindName) in StarlitSeason-Win64-Shipping.exe (UE 4.24, RVA 0x1602D80)
function Register()
    return "40 53 48 83 EC 30 45 33 D2 48 89 54 24 20 48 8B D9 48 8B C2 48 85 D2 74 2C 44 0F B7"
end

function OnMatchFound(MatchAddress)
    return MatchAddress
end
