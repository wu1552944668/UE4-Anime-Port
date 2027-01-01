-- Exact unique AOB for IConsoleManager::Get() in StarlitSeason-Win64-Shipping.exe (UE 4.24, RVA 0x1507690)
function Register()
    return "48 83 EC 38 48 83 3D 74 10 8F 03 00 0F 85 40 01 00 00 48 8B 0D 97 05 A0 03 48 89 7C"
end

function OnMatchFound(MatchAddress)
    return MatchAddress
end
