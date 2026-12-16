---
id: OHEMS-ARC-D-001
name: Detailed architecture (UML)
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [OHEMS-ARC-001]
---

# OHEMS-ARC-D-001 — Detailed architecture (UML)

Class-level view of `src/openhems`. The component view is in [L3 architecture](../L3-architectural/architecture.md), the algorithms are in the other L4 documents.

Reading the diagrams: only the main attributes and operations are shown. The vendored EMHASS is not detailed.

## Packages (ARC-D-001)

```plantuml
@startuml
left to right direction
package openhems {
  package "main, server" as app
  package "unix_socket_*" as ipc
  package modules {
    package network
    package arbiter
    package energy_strategy
    package planner
    package contract
    package persistence
    package util
    package web
  }
  package "emhass (vendored)" as emhass
}

app --> network
app --> energy_strategy
app --> persistence
app --> web
app --> ipc
web --> ipc : client side
ipc --> network : schedules, components
network --> arbiter
network --> contract
network --> persistence : record switching
energy_strategy --> network
energy_strategy --> planner
energy_strategy --> persistence : planning history
energy_strategy ..> emhass
planner ..> persistence : repository given by the caller
app ..> util
network ..> util
@enduml
```

`util` is used by most packages: only the two main links are drawn. `planner.planning` depends on nothing in OpenHEMS.

## Application, core server and IPC (ARC-D-002)

```plantuml
@startuml
class OpenHEMSApplication {
  +getNetworkFromConfiguration(logger, configurator) : Network
  +runManagementServer(event)
  +runWebServer(event)
  +run()
}
class OpenHEMSServer {
  -strategies : List<EnergyStrategy>
  -_cycleId : int
  +loop(now)
  +run(loopDelay)
  +check()
  +decrementTime(dt)
  +registerDecrementTime(node)
  +getSource() / setSource(source)
}
class ConfigurationManager {
  +loadYamlConfiguration(path)
  +get(key, type, default)
  +save(path)
}
class UnixSocketServer {
  +start()
  +stop()
}
class UnixSocketClient {
  +get_schedule()
  +update_schedule(...)
  +list_components()
}
enum UnixSocketAction
class OpenhemsHTTPServer {
  +run()
  +stop()
  +init_session()
}
class "Streamlit pages" as Pages <<separate process>>
class VpnDriver
class VpnDriverWireguard
class VpnDriverIncronServer
class VpnDriverIncronClient

OpenHEMSApplication *-- ConfigurationManager
OpenHEMSApplication *-- "0..1" OpenHEMSServer
OpenHEMSApplication *-- OpenhemsHTTPServer
OpenHEMSApplication ..> UnixSocketServer : creates
OpenHEMSServer --> Network
OpenHEMSServer *-- "*" EnergyStrategy
OpenHEMSServer *-- OpenHEMSDBServer
OpenhemsHTTPServer ..> Pages : starts
Pages ..> UnixSocketClient
UnixSocketClient ..> UnixSocketServer : JSON over Unix socket
UnixSocketClient ..> UnixSocketAction
UnixSocketServer ..> UnixSocketAction
UnixSocketServer --> OpenHEMSSchedule : read / update
OpenhemsHTTPServer ..> VpnDriverWireguard
OpenhemsHTTPServer ..> VpnDriverIncronClient : in Docker
VpnDriver <|-- VpnDriverWireguard
VpnDriver <|-- VpnDriverIncronServer
VpnDriverIncronServer *-- VpnDriverWireguard
VpnDriverIncronClient ..> VpnDriverIncronServer : request / response files
@enduml
```

## Network and nodes (ARC-D-003)

```plantuml
@startuml
class Network {
  +addNode(node)
  +getAll(filter) : List<Node>
  +updateStates()
  +getMarginPowerOn()
  +getCurrentPower(filter)
  +getHoursRanges()
  +getPrice(now) / getSellPrice(now)
  +switchOffAll()
  +notify(message)
}
abstract class Node {
  +id : str
  -_isActivate : bool
  +lock : Lock
  +isOn() : bool
  +switchOn(connect, register, reason) : bool
  +getCurrentPower() / getMaxPower()
  +isSwitchable() : bool
  +setActivate(value)
}
class InOutNode {
  +getMinPower() / getMarginPower()
}
class PublicPowerGrid {
  +getContract()
}
class SolarPanel
class Battery {
  +getCapacity() / getLevel()
}
class FakeBattery
class OutNode
class Switch {
  -_priority : int
  +strategyId : str
  +getSchedule()
  +isScheduled() : bool
  +decrementTime(dt)
}
class FeedbackSwitch {
  +check()
  +setToMin() / setToMax()
}
class HeatingSystem
abstract class OpenHEMSSchedule {
  +duration : int
  +timeout : datetime
  +is_scheduled()
  +set_schedule(duration, timeout)
}
class ApplianceConstraints {
  +check()
  +switch(connect)
  +decrementTime(dt)
}
class DurationConstraint {
  minOn
  minOff
  maxOn
  maxOff
}
class OnNodeManager
class PowerControler
class FeedbackModelizer
class TimeModelization
class NotificationManager

Network *-- "*" Node
Network *-- Arbiter
Network *-- NotificationManager
Network --> HomeStateUpdater
Node <|-- InOutNode
Node <|-- OutNode
InOutNode <|-- PublicPowerGrid
InOutNode <|-- SolarPanel
InOutNode <|-- Battery
Battery <|-- FakeBattery
OutNode <|-- Switch
Switch <|-- FeedbackSwitch
FeedbackSwitch <|-- HeatingSystem
OpenHEMSSchedule <|-- DurationSchedule
OpenHEMSSchedule <|-- EnergySchedule
OpenHEMSSchedule <|-- CycleSchedule
OpenHEMSSchedule <|-- CheapestSchedule
Switch *-- OpenHEMSSchedule
Node *-- "0..1" ApplianceConstraints
ApplianceConstraints *-- DurationConstraint
Node *-- "0..1" OnNodeManager
Node o-- "0..1" PowerControler
FeedbackSwitch *-- FeedbackModelizer
FeedbackModelizer *-- TimeModelization
@enduml
```

## Home-state updaters, feeders and contracts (ARC-D-004)

```plantuml
@startuml
abstract class HomeStateUpdater {
  +initNetwork(network)
  +updateNetwork()
  +switchOn(connect, node)
  +notify(message)
  +getFeeder(conf, ...) : Feeder
  +getNodes(conf)
}
class HomeAssistantAPI {
  +callAPI(url, data)
}
class FakeNetwork
class DomoticzAPI <<not wired>>

class Feeder {
  +getValue()
}
class SourceFeeder
class ConstFeeder
class StateFeeder
class RandomFeeder
class RotationFeeder
class SumFeeder
class SolarFeeder
class FakeSwitchFeeder
class GuessIsOnFeeder

class Contract <<factory>> {
  +{static} getContract(dict, conf, updater) : GenericContract
}
class GenericContract {
  +getPrice(now) / getSellPrice(now)
  +getHoursRanges()
  +inOffpeakRange(now)
}
class RTEContract
class RTETempoContract {
  +getColor()
  +getNextColor()
}
class RTEHeuresCreusesContract
class RTETarifBleuContract
class HoursRanges

HomeStateUpdater <|-- HomeAssistantAPI
HomeStateUpdater <|-- FakeNetwork
HomeStateUpdater <|-- DomoticzAPI

Feeder <|-- SourceFeeder
Feeder <|-- ConstFeeder
ConstFeeder <|-- StateFeeder
Feeder <|-- RandomFeeder
Feeder <|-- RotationFeeder
Feeder <|-- SumFeeder
Feeder <|-- SolarFeeder
Feeder <|-- FakeSwitchFeeder
Feeder <|-- GuessIsOnFeeder
HomeStateUpdater ..> Feeder : creates

PublicPowerGrid --> GenericContract
PublicPowerGrid ..> Contract
Contract ..> GenericContract : builds
GenericContract <|-- RTEContract
RTEContract <|-- RTETempoContract
RTEContract <|-- RTEHeuresCreusesContract
RTEContract <|-- RTETarifBleuContract
GenericContract *-- HoursRanges
@enduml
```

## Strategies (ARC-D-005)

```plantuml
@startuml
class EnergyStrategy {
  +strategyId : str
  +updateNetwork(dt, now)
  +check(now)
  +eval()
  +apply(dt, now)
  +switchSchedulable(node, on)
  +switchOffAll()
  +switchOnMax()
  +request(node, on, reason, ...)
}
class OffPeakStrategy
class SwitchoffStrategy
class PlannerStrategy {
  +plan : Plan
  +eval()
  +apply(dt, now)
}
class SimulatedAnnealingStrategy
class EmhassStrategy
class SolarBasedStrategy {
  +isDayTime()
  +getAutonomousRatio()
}
class SolarNoSellStrategy
class OffGridStrategy <<not wired>>
class HybridInverterStrategy <<not wired>>
class SourceInverterStrategy <<not wired>>
class OptimizationAlgorithm
class EmhassAdapter
class GeoPosition

EnergyStrategy <|-- OffPeakStrategy
EnergyStrategy <|-- SwitchoffStrategy
EnergyStrategy <|-- PlannerStrategy
EnergyStrategy <|-- SimulatedAnnealingStrategy
EnergyStrategy <|-- EmhassStrategy
EnergyStrategy <|-- SolarBasedStrategy
SolarBasedStrategy <|-- SolarNoSellStrategy
SolarBasedStrategy <|-- OffGridStrategy
SolarBasedStrategy <|-- HybridInverterStrategy
SolarBasedStrategy <|-- SourceInverterStrategy
SolarBasedStrategy *-- GeoPosition
SimulatedAnnealingStrategy *-- OptimizationAlgorithm
EmhassStrategy *-- EmhassAdapter
EnergyStrategy --> Network
EnergyStrategy ..> Arbiter : requests
@enduml
```

`<<not wired>>`: the class exists but `OpenHEMSServer._initStrategies` (or the network factory, for updaters) never instantiates it.

## Arbiter and planner (ARC-D-006)

```plantuml
@startuml
class Arbiter {
  +decisions : List<Decision>
  +inOverLoadMode : bool
  +setPrecedence(strategyIds)
  +canSwitchOn(node)
  +submit(node, on, source, reason, register, persistent)
  +force(node, on, source, reason, register)
  +apply() : List<Decision>
  +checkOverload()
}
class Request {
  node
  on
  source
  reason
  register
  persistent
  seq
}
class Decision {
  node
  on
  source
  reason
  applied
  why
}
class PlannerStrategy

package "modules.planner" {
  class Slot <<dataclass>> {
    start
    end
    buy
    sell
    solar
    base
  }
  class Need <<dataclass>> {
    id
    power
    duration
    priority
    deadline
    minRun
    isOn
  }
  class NodePlan <<dataclass>> {
    id
    on : List<bool>
    cost
    energy
    shortfall
  }
  class Plan <<dataclass>> {
    created
    cost
    slotAt(when)
    isOn(nodeId, when)
    periods(nodeId)
  }
  class planning <<module>> {
    buildSlots(...)
    selectSlots(...)
    makePlan(...)
  }
  class HistoryProfile {
    +fit(repository, now, days)
    +solar(when)
    +base(when)
  }
}

Arbiter o-- "*" Request
Arbiter *-- "*" Decision
PlannerStrategy ..> planning
PlannerStrategy ..> HistoryProfile
PlannerStrategy *-- "0..1" Plan
planning ..> Plan : creates
planning ..> Need : reads
Plan o-- "*" Slot
Plan *-- "*" NodePlan
HistoryProfile ..> Repository : samples
@enduml
```

## Persistence (ARC-D-007)

```plantuml
@startuml
class OpenHEMSDBServer {
  +loop(now)
  +raise_event(event)
  +record(record)
  +getRepository()
  +close()
}
class Recorder {
  +newStep(stepType, deviceId)
  +record(data)
  +commit()
}
abstract class Repository {
  +{abstract} save_event(event)
  +{abstract} save_sample(sample)
  +{abstract} save_price(price)
  +{abstract} get_samples(...)
  +{abstract} get_events(...)
  +{abstract} purge(before)
  +{abstract} purge_to_size(maxSize)
}
class SqliteRepository {
  +save_optimization(run)
  +save_forecast(forecast)
}
class SampleDB
class PriceDB
class EventDB
class RecordDB
class OptimizationRun
class ForecastDB
class NetworkSnapshot
enum EventType

OpenHEMSDBServer o-- "0..1" Repository
Repository <|-- SqliteRepository
Recorder ..> OpenHEMSDBServer
FeedbackModelizer *-- Recorder
Node ..> EventDB : on switch
Repository ..> SampleDB
Repository ..> PriceDB
Repository ..> EventDB
Repository ..> RecordDB
Repository ..> NetworkSnapshot
SqliteRepository ..> OptimizationRun
SqliteRepository ..> ForecastDB
EventDB --> EventType
@enduml
```

## One cycle of arbitration (ARC-D-008)

```plantuml
@startuml
participant OpenHEMSServer as Server
participant Arbiter
participant EnergyStrategy as Strategy
participant Network
participant Node
participant OpenHEMSDBServer as DB
participant "HomeStateUpdater" as Updater

Server -> Network : updateStates()
Server -> Arbiter : checkOverload()
opt negative power margin
  Arbiter -> Node : force off, lowest priority first, then deactivate
end
Server -> Node : decrementTime(dt)
loop each strategy, in configuration order
  Server -> Strategy : updateNetwork(dt, now)
  Strategy -> Arbiter : submit(node, on, source, reason)
end
Server -> Arbiter : apply()
Arbiter -> Arbiter : add pending persistent requests
Arbiter -> Arbiter : one request per node (source precedence, then latest)
loop switch off first, then switch on by priority
  alt node already in the wanted state
    Arbiter -> Arbiter : nothing to do
  else switch on, device deactivated or margin too small
    Arbiter -> Arbiter : Decision(applied = false)
  else
    Arbiter -> Node : switchOn(on)
    Node -> Updater : switchOn(on, node)
    Arbiter -> Arbiter : Decision(applied)
  end
end
note over Arbiter : a persistent request not done is kept for the next cycle
Server -> DB : loop(now)
@enduml
```

## Planner evaluation (ARC-D-009)

```plantuml
@startuml
start
:Cut the horizon in priced slots (buildSlots);
:Forecast solar and other consumptions (HistoryProfile.fit);
note right: current consumption is used if there is no history
:Compute the grid limit (max power - margin);
:Build the needs from scheduled simple switches;
note right: FeedbackSwitch and HeatingSystem are excluded
while (next need, by priority?) is (yes)
  :Cost of each slot, and whether it is allowed;
  :Choose the cheapest slots (selectSlots, dynamic programming);
  :Remove the used power and solar surplus;
endwhile (no)
:Log and record the plan;
stop
@enduml
```
